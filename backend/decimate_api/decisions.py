from datetime import timedelta

from .research_models import (
    Brief, Candidate, CandidateStatus, Constraint, DecisionEvent, DecisionRequest,
    Evidence, EvidenceField, ManualCandidateRequest, Research, new_id, now,
)

PRICE_MAX_AGE = timedelta(days=1)


def _latest_choice(research: Research, candidate: Candidate) -> DecisionEvent | None:
    reversed_ids = {event.reverses for event in research.history if event.reverses}
    return next((
        event for event in reversed(research.history)
        if event.candidate_id == candidate.id
        and event.kind in ("user_eliminated", "user_shortlisted")
        and event.id not in reversed_ids
    ), None)


def _assessment(candidate: Candidate, brief: Brief) -> tuple[list[Constraint], list[str], list[str]]:
    evidence = {item.field: item for item in candidate.evidence}
    price = evidence.get("price_try")
    screen = evidence.get("screen_inches")
    failed: list[Constraint] = []
    reasons = []
    pending = []
    if brief.budget_try is not None:
        if price is not None and now() - price.checked_at > PRICE_MAX_AGE:
            pending.append("Price is historical and needs a fresh check.")
        elif not _verified(price):
            pending.append("Price needs verification.")
        elif price.value > brief.budget_try:
            failed.append("budget")
            reasons.append(f"Price {price.value:,.0f} TL exceeds the {brief.budget_try:,.0f} TL limit.")
    if brief.min_screen_inches is not None:
        if not _verified(screen):
            pending.append("Screen size needs verification.")
        elif screen.value < brief.min_screen_inches:
            failed.append("screen")
            reasons.append(f"Screen {screen.value:g} in is below the {brief.min_screen_inches:g} in minimum.")
    return failed, reasons, pending


def _verified(evidence: Evidence | None) -> bool:
    return evidence is not None and evidence.verification == "verified" and evidence.value is not None


def _evaluate(research: Research, candidate: Candidate) -> None:
    choice = _latest_choice(research, candidate)
    failed, reasons, pending = _assessment(candidate, research.brief)
    status: CandidateStatus
    if failed:
        status, reason = "eliminated", " ".join(reasons)
    elif choice and choice.kind == "user_eliminated":
        status, reason = "eliminated", choice.reason
    elif pending:
        status, reason = "pending", " ".join(pending)
    elif choice and choice.kind == "user_shortlisted":
        status, reason = "shortlisted", choice.reason
    else:
        status, reason = "active", "Meets the confirmed hard conditions in the available evidence."
    candidate.status = status
    candidate.failed_constraints = failed
    candidate.reason = reason
    candidate.can_undo = choice is not None


def _evidence_ids(candidate: Candidate) -> list[str]:
    return [evidence.id for evidence in candidate.evidence]


def _record_evaluation(research: Research, candidate: Candidate) -> None:
    previous = (candidate.status, candidate.reason)
    _evaluate(research, candidate)
    if (candidate.status, candidate.reason) != previous:
        research.history.append(DecisionEvent(
            kind="candidate_evaluated",
            reason=candidate.reason,
            candidate_id=candidate.id,
            previous_status=previous[0],
            status=candidate.status,
            evidence_ids=_evidence_ids(candidate),
        ))


def confirm_brief(research: Research, brief: Brief) -> None:
    if (research.researched or research.candidates) and brief.category != research.brief.category:
        raise ValueError("Start a new research session to change the product category.")
    if research.confirmed and research.brief == brief:
        return
    changed: set[Constraint] = set()
    if research.brief.budget_try != brief.budget_try:
        changed.add("budget")
    if research.brief.min_screen_inches != brief.min_screen_inches:
        changed.add("screen")
    research.history.append(DecisionEvent(
        kind="brief_changed" if research.confirmed else "brief_confirmed",
        reason="User confirmed the edited brief." if research.confirmed else "User confirmed the brief.",
        brief=brief,
    ))
    research.brief = brief
    research.confirmed = True
    research.follow_up = None
    if changed:
        for candidate in research.candidates:
            if not candidate.failed_constraints or changed.intersection(candidate.failed_constraints):
                _record_evaluation(research, candidate)
        _clear_ineligible_selection(research)


def complete_research(research: Research, candidates: list[Candidate]) -> None:
    research.candidates.extend(candidates)
    research.researched = True
    research.history.append(DecisionEvent(
        kind="research_completed",
        reason=f"Recorded {len(candidates)} candidates from the synthetic demo catalog.",
    ))
    for candidate in candidates:
        _record_evaluation(research, candidate)


def add_candidate(research: Research, payload: ManualCandidateRequest) -> None:
    if not research.confirmed:
        raise ValueError("Confirm the brief before adding a candidate.")
    candidate_id = "manual-" + new_id()
    checked_at = now()
    observations: tuple[tuple[EvidenceField, int | float | None], ...] = (
        ("price_try", payload.price_try),
        ("screen_inches", payload.screen_inches),
    )
    candidate = Candidate(
        id=candidate_id,
        name=payload.name,
        model_code=payload.model_code,
        note=payload.note or "",
        evidence=[
            Evidence(
                id=f"{candidate_id}-{field}",
                field=field,
                value=value,
                verification=("verified" if payload.source_checked else "unverified")
                if value is not None else "unknown",
                source_label="User-supplied source",
                source_url=str(payload.source_url),
                checked_at=checked_at,
                mode="manual",
            )
            for field, value in observations
        ],
    )
    research.candidates.append(candidate)
    research.history.append(DecisionEvent(
        kind="candidate_added",
        candidate_id=candidate.id,
        reason="User added a candidate from a source link.",
        evidence_ids=_evidence_ids(candidate),
    ))
    _record_evaluation(research, candidate)


def apply_choice(research: Research, candidate: Candidate, decision: DecisionRequest) -> None:
    before = candidate.status
    if decision.action == "undo":
        choice = _latest_choice(research, candidate)
        if choice is None:
            raise ValueError("This candidate has no user decision to undo.")
        event = DecisionEvent(
            kind="decision_reversed", reason=f"Undid user decision: {choice.reason}", reverses=choice.id,
        )
    elif decision.action == "shortlist":
        if candidate.status != "active":
            raise ValueError("Only active candidates can be shortlisted.")
        event = DecisionEvent(
            kind="user_shortlisted", reason=decision.reason or "User added this candidate to the shortlist.",
        )
    else:
        if candidate.status == "eliminated":
            raise ValueError("This candidate is already eliminated.")
        event = DecisionEvent(kind="user_eliminated", reason=decision.reason or "")
    event.candidate_id = candidate.id
    event.previous_status = before
    event.evidence_ids = _evidence_ids(candidate)
    research.history.append(event)
    _evaluate(research, candidate)
    event.status = candidate.status
    _clear_ineligible_selection(research)


def select_candidate(research: Research, candidate: Candidate | None) -> None:
    if candidate and candidate.status not in ("active", "shortlisted"):
        raise ValueError("Choose an active or shortlisted candidate.")
    selection = candidate.id if candidate else None
    if selection == research.selection:
        return
    research.history.append(DecisionEvent(
        kind="final_selected" if candidate else "final_cleared",
        reason=f"User selected {candidate.name}." if candidate else "User cleared the final selection.",
        candidate_id=selection or research.selection,
        evidence_ids=_evidence_ids(candidate) if candidate else [],
    ))
    research.selection = selection


def _clear_ineligible_selection(research: Research) -> None:
    candidate = next((item for item in research.candidates if item.id == research.selection), None)
    if candidate and candidate.status in ("eliminated", "pending"):
        research.history.append(DecisionEvent(
            kind="final_cleared", reason=f"Cleared the final selection because {candidate.name} is {candidate.status}.",
            candidate_id=candidate.id, evidence_ids=_evidence_ids(candidate),
        ))
        research.selection = None
