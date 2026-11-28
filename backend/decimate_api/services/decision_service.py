"""Authoritative candidate state transitions.

Only this module mutates ``Candidate.state``. Every change appends a ``DecisionEvent``;
events are never edited or deleted. LLM agents can only create ``Suggestion`` rows, which
turn into state changes through ``user_eliminate`` after explicit approval.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import func, select

from ..db.models import Candidate, DecisionEvent, Evidence, Requirement, Research, Suggestion
from ..domain.engine import EvidenceFact, Evaluation, RequirementSpec, evaluate
from ..domain.enums import (
    Actor,
    CandidateState,
    DecisionKind,
    EvidenceKind,
    RequirementKind,
    SourceType,
    SuggestionStatus,
)
from ..domain.identity import identity_key
from .context import Ctx
from .errors import BriefNotConfirmed, DomainError, NotFound

S = CandidateState


# --------------------------------------------------------------------------- inputs


def active_requirements(ctx: Ctx, research_id: str) -> list[Requirement]:
    return list(ctx.db.scalars(select(Requirement).where(Requirement.research_id == research_id, Requirement.active.is_(True)).order_by(Requirement.created_at)))


def requirement_specs(ctx: Ctx, research_id: str) -> list[RequirementSpec]:
    return [
        RequirementSpec(id=r.id, attribute=r.attribute, label=r.label, kind=RequirementKind(r.kind), operator=r.operator, value=r.value, unit=r.unit)
        for r in active_requirements(ctx, research_id)
    ]


def evidence_facts(ctx: Ctx, candidate_id: str) -> list[EvidenceFact]:
    rows = ctx.db.scalars(
        select(Evidence).where(Evidence.candidate_id == candidate_id, Evidence.kind.in_([EvidenceKind.SPEC.value, EvidenceKind.OFFER.value]))
    )
    return [
        EvidenceFact(id=e.id, key=e.key, value=e.value, source_type=SourceType(e.source_type), confidence=e.confidence, retrieved_at=e.retrieved_at, source_url=e.source_url, kind=e.kind)
        for e in rows
    ]


def evaluate_candidate(ctx: Ctx, research: Research, candidate: Candidate) -> Evaluation:
    return evaluate(requirement_specs(ctx, research.id), evidence_facts(ctx, candidate.id), ctx.policy, ctx.now)


# --------------------------------------------------------------------------- history


def timeline(ctx: Ctx, candidate_id: str) -> list[DecisionEvent]:
    return list(ctx.db.scalars(select(DecisionEvent).where(DecisionEvent.candidate_id == candidate_id).order_by(DecisionEvent.seq)))


def reversed_ids(events: list[DecisionEvent]) -> set[str]:
    """Which events are currently undone. Reversing a reversal re-instates the original."""
    by_id = {e.id: e for e in events}
    out: set[str] = set()
    for e in events:
        if e.reverses_event_id:
            target = by_id.get(e.reverses_event_id)
            if target is not None and target.kind == DecisionKind.REVERSAL.value:
                out.discard(target.reverses_event_id or "")
            out.add(e.reverses_event_id)
    return out


def latest_effective(events: list[DecisionEvent]) -> DecisionEvent | None:
    undone = reversed_ids(events)
    for e in reversed(events):
        if e.kind != DecisionKind.RECHECK.value and e.id not in undone:
            return e
    return None


def current_basis(events: list[DecisionEvent]) -> DecisionEvent | None:
    """The event whose reason and requirement ids explain the candidate's present state:
    the latest effective event, or a later recheck that refreshed its reasons."""
    last = latest_effective(events)
    if last is None:
        return None
    later = [e for e in events if e.seq > last.seq and e.kind == DecisionKind.RECHECK.value]
    return later[-1] if later else last


def _next_seq(ctx: Ctx, research_id: str) -> int:
    return (ctx.db.scalar(select(func.max(DecisionEvent.seq)).where(DecisionEvent.research_id == research_id)) or 0) + 1


def record(
    ctx: Ctx, research: Research, cand: Candidate, kind: DecisionKind, actor: Actor, to_state: CandidateState, reason: str,
    requirement_ids: list[str] | None = None, evidence_ids: list[str] | None = None, reverses: str | None = None,
    suggestion_id: str | None = None, details: dict[str, Any] | None = None,
) -> DecisionEvent:
    ev = DecisionEvent(
        seq=_next_seq(ctx, research.id), research_id=research.id, candidate_id=cand.id, kind=kind.value, actor=actor.value,
        from_state=cand.state if kind != DecisionKind.CANDIDATE_ADDED else None, to_state=to_state.value, reason=reason,
        requirement_ids=list(dict.fromkeys(requirement_ids or [])), evidence_ids=list(dict.fromkeys(evidence_ids or [])),
        brief_revision=research.brief_revision, reverses_event_id=reverses, suggestion_id=suggestion_id, details=details or {}, created_at=ctx.now,
    )
    cand.state = to_state.value
    ctx.db.add(ev)
    ctx.db.flush()
    return ev


def _violation_reason(ev: Evaluation) -> str:
    return "; ".join(f"{c.label} violated (observed {', '.join(map(str, c.observed))})" for c in ev.violated_hard)


def _flat(lists: list[list[str]]) -> list[str]:
    return list(dict.fromkeys(i for l in lists for i in l))


# --------------------------------------------------------------------------- automatic rules


def apply_evaluation(ctx: Ctx, research: Research, cand: Candidate, ev: Evaluation, selective_ids: set[str] | None = None) -> list[DecisionEvent]:
    """Apply the engine's verdict to one candidate. Returns the events created."""
    cur = S(cand.state)
    proposed = ev.proposed_state
    v_ids = [c.requirement_id for c in ev.violated_hard]
    v_evidence = _flat([c.evidence_ids for c in ev.violated_hard])

    if cur == S.ELIMINATED:
        events = timeline(ctx, cand.id)
        last = latest_effective(events)
        if last is None or last.actor == Actor.USER.value:
            return []  # user decisions are never overridden by automatic rules
        later = [e for e in events if e.seq > last.seq and e.kind == DecisionKind.RECHECK.value]
        recorded = set((later[-1] if later else last).requirement_ids)
        if selective_ids is not None and not (recorded & selective_ids):
            return []  # unrelated to what changed: stays eliminated, untouched
        if proposed == S.ELIMINATED:
            if set(v_ids) != recorded:
                return [record(ctx, research, cand, DecisionKind.RECHECK, Actor.SYSTEM, S.ELIMINATED, _violation_reason(ev), v_ids, v_evidence)]
            return []
        target = S.SHORTLISTED if (last.from_state == S.SHORTLISTED.value and proposed == S.ACTIVE) else proposed
        return [record(ctx, research, cand, DecisionKind.AUTO_REOPEN, Actor.SYSTEM, target, "No hard constraint is violated by current requirements and evidence.", sorted(recorded), _flat([c.evidence_ids for c in ev.checks]))]

    if proposed == S.ELIMINATED:
        return [record(ctx, research, cand, DecisionKind.AUTO_ELIMINATE, Actor.SYSTEM, S.ELIMINATED, _violation_reason(ev), v_ids, v_evidence)]
    if cur == S.SHORTLISTED or proposed == cur:
        return []
    if proposed == S.PENDING:
        unresolved = ev.unresolved_hard
        reason = "; ".join(f"{c.label}: {c.verdict.value} ({c.detail})" for c in unresolved)
        return [record(ctx, research, cand, DecisionKind.MARK_PENDING, Actor.SYSTEM, S.PENDING, reason, [c.requirement_id for c in unresolved], _flat([c.evidence_ids + c.unverified_evidence_ids for c in unresolved]))]
    return [record(ctx, research, cand, DecisionKind.MARK_ACTIVE, Actor.SYSTEM, S.ACTIVE, "All hard constraints are verified.", [], _flat([c.evidence_ids for c in ev.checks if c.kind == RequirementKind.HARD]))]


def reevaluate_candidate(ctx: Ctx, research: Research, cand: Candidate) -> list[DecisionEvent]:
    if research.brief_confirmed_revision is None:
        return []
    return apply_evaluation(ctx, research, cand, evaluate_candidate(ctx, research, cand))


def reevaluate(ctx: Ctx, research: Research, changed_requirement_ids: set[str] | None = None) -> list[DecisionEvent]:
    """Re-evaluate after a requirement change. Only candidates whose recorded elimination
    reasons touch ``changed_requirement_ids`` can be reopened; others stay as they are."""
    if research.brief_confirmed_revision is None:
        return []
    events: list[DecisionEvent] = []
    for cand in ctx.db.scalars(select(Candidate).where(Candidate.research_id == research.id).order_by(Candidate.created_at)):
        ev = evaluate_candidate(ctx, research, cand)
        events += apply_evaluation(ctx, research, cand, ev, selective_ids=changed_requirement_ids)
    return events


def add_candidate(ctx: Ctx, research: Research, name: str, brand: str | None = None, model: str | None = None, product_url: str | None = None, discovered_via: str = "research") -> Candidate:
    if research.brief_confirmed_revision is None:
        raise BriefNotConfirmed()
    cand = Candidate(research_id=research.id, name=name.strip(), brand=brand, model=model, identity_key=identity_key(name, brand, model), product_url=product_url, discovered_via=discovered_via, state=S.ACTIVE.value, created_at=ctx.now)
    ctx.db.add(cand)
    ctx.db.flush()
    record(ctx, research, cand, DecisionKind.CANDIDATE_ADDED, Actor.SYSTEM, S.ACTIVE, f"Added via {discovered_via}.")
    reevaluate_candidate(ctx, research, cand)
    return cand


# --------------------------------------------------------------------------- user decisions


def _need(research: Research) -> None:
    if research.brief_confirmed_revision is None:
        raise BriefNotConfirmed()


def user_eliminate(ctx: Ctx, research: Research, cand: Candidate, reason: str = "", requirement_ids: list[str] | None = None, suggestion_id: str | None = None) -> list[DecisionEvent]:
    _need(research)
    if cand.state == S.ELIMINATED.value:
        raise DomainError("Candidate is already eliminated.", 409, "already_eliminated")
    valid = {r.id for r in active_requirements(ctx, research.id)}
    unknown = [r for r in (requirement_ids or []) if r not in valid]
    if unknown:
        raise DomainError(f"Unknown requirement ids: {unknown}", 422, "unknown_requirement")
    ev = evaluate_candidate(ctx, research, cand)
    support = _flat([c.evidence_ids for c in ev.checks if c.requirement_id in (requirement_ids or [])])
    final_reason = reason.strip() or "Excluded manually by user."
    out = [record(ctx, research, cand, DecisionKind.USER_ELIMINATE, Actor.USER, S.ELIMINATED, final_reason, requirement_ids, support, suggestion_id=suggestion_id)]
    return out


def user_shortlist(ctx: Ctx, research: Research, cand: Candidate, reason: str = "") -> list[DecisionEvent]:
    _need(research)
    if cand.state == S.ELIMINATED.value:
        raise DomainError("Eliminated candidates cannot be shortlisted; reopen or restore them first.", 409, "eliminated")
    if cand.state == S.SHORTLISTED.value:
        raise DomainError("Candidate is already shortlisted.", 409, "already_shortlisted")
    return [record(ctx, research, cand, DecisionKind.USER_SHORTLIST, Actor.USER, S.SHORTLISTED, reason or "Shortlisted by the user.")]


def user_unshortlist(ctx: Ctx, research: Research, cand: Candidate, reason: str = "") -> list[DecisionEvent]:
    _need(research)
    if cand.state != S.SHORTLISTED.value:
        raise DomainError("Candidate is not shortlisted.", 409, "not_shortlisted")
    target = evaluate_candidate(ctx, research, cand).proposed_state
    if target == S.ELIMINATED:
        target = S.PENDING
    return [record(ctx, research, cand, DecisionKind.USER_UNSHORTLIST, Actor.USER, target, reason or "Removed from shortlist by the user.")]


def _blocking(ev: Evaluation) -> DomainError:
    return DomainError(
        "The candidate still violates mandatory requirements; change the requirement or the evidence instead of overriding it.", 409, "still_violates_hard_constraint",
        {"requirements": [{"id": c.requirement_id, "label": c.label, "observed": c.observed, "evidence_ids": c.evidence_ids} for c in ev.violated_hard]},
    )


def user_reopen(ctx: Ctx, research: Research, cand: Candidate, reason: str = "") -> list[DecisionEvent]:
    _need(research)
    if cand.state != S.ELIMINATED.value:
        raise DomainError("Candidate is not eliminated.", 409, "not_eliminated")
    ev = evaluate_candidate(ctx, research, cand)
    if ev.proposed_state == S.ELIMINATED:
        raise _blocking(ev)
    last = latest_effective(timeline(ctx, cand.id))
    target = S.SHORTLISTED if (last and last.from_state == S.SHORTLISTED.value and ev.proposed_state == S.ACTIVE) else ev.proposed_state
    return [record(ctx, research, cand, DecisionKind.USER_REOPEN, Actor.USER, target, reason or "Reopened by the user.")]


def reverse(ctx: Ctx, research: Research, cand: Candidate, event_id: str, reason: str = "") -> list[DecisionEvent]:
    """Undo the latest effective state change. The original event stays in the history."""
    _need(research)
    events = timeline(ctx, cand.id)
    target = next((e for e in events if e.id == event_id), None)
    if target is None:
        raise NotFound("Decision event")
    if target.kind in (DecisionKind.CANDIDATE_ADDED.value, DecisionKind.RECHECK.value):
        raise DomainError("This event cannot be reversed.", 409, "not_reversible")
    latest = latest_effective(events)
    if latest is None or latest.id != target.id:
        raise DomainError("Only the latest effective decision for a candidate can be reversed; reverse newer ones first.", 409, "not_latest", {"latest_event_id": latest.id if latest else None})
    restore = S(target.from_state or S.ACTIVE.value)
    ev = evaluate_candidate(ctx, research, cand)
    # Undoing an automatic elimination is only possible once the violation is gone.
    if restore != S.ELIMINATED and ev.proposed_state == S.ELIMINATED and target.actor == Actor.SYSTEM.value:
        raise _blocking(ev)
    rev = record(ctx, research, cand, DecisionKind.REVERSAL, Actor.USER, restore, reason or f"Reversed {target.kind}.", target.requirement_ids, target.evidence_ids, reverses=target.id)
    out = [rev]
    out += apply_evaluation(ctx, research, cand, evaluate_candidate(ctx, research, cand))
    return out


# --------------------------------------------------------------------------- suggestions


def add_suggestion(ctx: Ctx, research: Research, cand: Candidate, requirement_ids: list[str], rationale: str, evidence_ids: list[str] | None = None) -> Suggestion | None:
    """Agents propose; they never decide. Only preference requirements may be cited."""
    prefs = {r.id for r in active_requirements(ctx, research.id) if r.kind == RequirementKind.PREFERENCE.value}
    ids = [r for r in requirement_ids if r in prefs]
    if not ids or cand.state == S.ELIMINATED.value:
        return None
    existing = ctx.db.scalar(select(Suggestion).where(Suggestion.candidate_id == cand.id, Suggestion.status == SuggestionStatus.PROPOSED.value))
    if existing:
        return None
    s = Suggestion(research_id=research.id, candidate_id=cand.id, requirement_ids=ids, evidence_ids=evidence_ids or [], rationale=rationale, created_at=ctx.now)
    ctx.db.add(s)
    ctx.db.flush()
    return s


def resolve_suggestion(ctx: Ctx, research: Research, suggestion_id: str, approve: bool, reason: str = "") -> tuple[Suggestion, list[DecisionEvent]]:
    s = ctx.db.get(Suggestion, suggestion_id)
    if s is None or s.research_id != research.id:
        raise NotFound("Suggestion")
    if s.status != SuggestionStatus.PROPOSED.value:
        raise DomainError("Suggestion was already resolved.", 409, "already_resolved")
    events: list[DecisionEvent] = []
    if approve:
        cand = ctx.db.get(Candidate, s.candidate_id)
        events = user_eliminate(ctx, research, cand, reason or s.rationale, s.requirement_ids, suggestion_id=s.id)
    s.status = (SuggestionStatus.APPROVED if approve else SuggestionStatus.REJECTED).value
    s.resolved_at = ctx.now
    return s, events


# --------------------------------------------------------------------------- reporting


def blockers_report(ctx: Ctx, research: Research) -> dict[str, Any]:
    cands = list(ctx.db.scalars(select(Candidate).where(Candidate.research_id == research.id)))
    suitable = [c for c in cands if c.state != S.ELIMINATED.value]
    reqs = {r.id: r for r in active_requirements(ctx, research.id)}
    counts: dict[str, int] = {}
    for c in cands:
        if c.state == S.ELIMINATED.value:
            last = current_basis(timeline(ctx, c.id))
            for rid in (last.requirement_ids if last else []):
                counts[rid] = counts.get(rid, 0) + 1
    blockers = [
        {"requirement_id": rid, "label": reqs[rid].label or reqs[rid].attribute, "kind": reqs[rid].kind, "eliminated_candidates": n}
        for rid, n in sorted(counts.items(), key=lambda kv: -kv[1]) if rid in reqs
    ]
    exhausted = bool(cands) and not suitable
    return {
        "candidates_total": len(cands), "suitable_candidates": len(suitable), "exhausted": exhausted, "blockers": blockers if exhausted else blockers,
        "options": ["change_requirements", "expand_research", "postpone_decision"] if exhausted else [],
        "message": "No suitable candidate remains. The requirements listed in `blockers` eliminated the most candidates; you can change them, expand the research, or postpone the decision." if exhausted else "",
    }
