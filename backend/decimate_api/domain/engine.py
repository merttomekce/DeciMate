"""Deterministic requirement evaluation.

The engine is a pure function of (requirements, evidence facts, policy, now). It never
calls an LLM. Rules:

* A hard constraint is ``VIOLATED`` only when sufficiently reliable evidence shows it.
* Missing / low-reliability evidence -> ``UNKNOWN``; reliable evidence that disagrees on
  the outcome -> ``CONFLICTING``; only outdated time-sensitive evidence -> ``STALE``.
  All three keep a candidate PENDING; none can eliminate it.
* Preferences are evaluated separately and never produce an elimination.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from pydantic import BaseModel, Field

from .enums import CandidateState, Operator, RequirementKind, SourceType, Verdict
from .normalization import OFFER_KEYS


class RequirementSpec(BaseModel):
    id: str
    attribute: str
    label: str = ""
    kind: RequirementKind
    operator: Operator
    value: Any = None
    unit: str | None = None


class EvidenceFact(BaseModel):
    id: str
    key: str
    value: Any
    source_type: SourceType
    confidence: float = 1.0
    retrieved_at: datetime
    source_url: str | None = None
    kind: str = "spec"


class Policy(BaseModel):
    price_freshness: timedelta = timedelta(hours=24)
    min_confidence: float = 0.6
    reliable_sources: frozenset[SourceType] = frozenset(
        {SourceType.MANUFACTURER, SourceType.RETAILER, SourceType.USER_PROVIDED}
    )
    numeric_tolerance: float = 1e-9


class RequirementCheck(BaseModel):
    requirement_id: str
    attribute: str
    label: str
    kind: RequirementKind
    verdict: Verdict
    observed: list[Any] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    unverified_evidence_ids: list[str] = Field(default_factory=list)
    detail: str = ""


class Evaluation(BaseModel):
    checks: list[RequirementCheck]
    proposed_state: CandidateState

    @property
    def violated_hard(self) -> list[RequirementCheck]:
        return [c for c in self.checks if c.kind == RequirementKind.HARD and c.verdict == Verdict.VIOLATED]

    @property
    def unresolved_hard(self) -> list[RequirementCheck]:
        return [
            c
            for c in self.checks
            if c.kind == RequirementKind.HARD
            and c.verdict in (Verdict.UNKNOWN, Verdict.CONFLICTING, Verdict.STALE)
        ]

    @property
    def preference_misses(self) -> list[RequirementCheck]:
        return [c for c in self.checks if c.kind == RequirementKind.PREFERENCE and c.verdict == Verdict.VIOLATED]


# --------------------------------------------------------------------------- comparison


def _num(x: Any) -> float | None:
    if isinstance(x, bool):
        return None
    if isinstance(x, (int, float)):
        return float(x)
    return None


def _s(x: Any) -> str:
    return str(x).strip().casefold()


def compare(op: Operator, observed: Any, target: Any) -> bool | None:
    """Return True/False, or None when the values cannot be compared (-> unknown)."""
    if op in (Operator.LTE, Operator.GTE, Operator.LT, Operator.GT):
        o, t = _num(observed), _num(target)
        if o is None or t is None:
            return None
        return {Operator.LTE: o <= t, Operator.GTE: o >= t, Operator.LT: o < t, Operator.GT: o > t}[op]
    if op == Operator.IS_TRUE:
        return observed if isinstance(observed, bool) else None
    if op in (Operator.EQ, Operator.NEQ):
        o, t = _num(observed), _num(target)
        if o is not None and t is not None:
            eq = abs(o - t) <= 1e-9
        elif isinstance(observed, bool) or isinstance(target, bool):
            if not (isinstance(observed, bool) and isinstance(target, bool)):
                return None
            eq = observed == target
        else:
            eq = _s(observed) == _s(target)
        return eq if op == Operator.EQ else not eq
    if op == Operator.INCLUDES:
        wanted = target if isinstance(target, list) else [target]
        if isinstance(observed, list):
            have = {_s(v) for v in observed}
            return all(_s(w) in have for w in wanted)
        if isinstance(observed, str):
            return all(_s(w) in observed.casefold() for w in wanted)
        return None
    if op == Operator.ONE_OF:
        options = target if isinstance(target, list) else [target]
        if isinstance(observed, (list, dict)):
            return None
        return _s(observed) in {_s(v) for v in options}
    return None


def describe(req: RequirementSpec) -> str:
    sym = {"lte": "<=", "gte": ">=", "lt": "<", "gt": ">", "eq": "=", "neq": "!=", "includes": "includes", "one_of": "in", "is_true": "is true"}[req.operator.value]
    tail = "" if req.operator == Operator.IS_TRUE else f" {req.value}"
    unit = f" {req.unit}" if req.unit and req.operator != Operator.IS_TRUE else ""
    return f"{req.label or req.attribute} {sym}{tail}{unit}".strip()


# --------------------------------------------------------------------------- evaluation


def latest_per_source(facts: list[EvidenceFact]) -> list[EvidenceFact]:
    """A newer observation from the same source supersedes the older one for current-state
    reasoning. The older record stays in storage as history."""
    best: dict[tuple[str, str], EvidenceFact] = {}
    for f in facts:
        k = (f.source_url or f.id, f.key)
        cur = best.get(k)
        if cur is None or f.retrieved_at > cur.retrieved_at:
            best[k] = f
    return list(best.values())


def _check_requirement(req: RequirementSpec, facts: list[EvidenceFact], policy: Policy, now: datetime) -> RequirementCheck:
    base = dict(requirement_id=req.id, attribute=req.attribute, label=describe(req), kind=req.kind)
    relevant = latest_per_source([f for f in facts if f.key == req.attribute])
    reliable = [f for f in relevant if f.source_type in policy.reliable_sources and f.confidence >= policy.min_confidence]
    unverified = [f.id for f in relevant if f not in reliable]
    if not reliable:
        why = "only low-reliability evidence" if unverified else "no evidence"
        return RequirementCheck(**base, verdict=Verdict.UNKNOWN, unverified_evidence_ids=unverified, detail=f"Cannot verify: {why}.")

    is_offer = req.attribute in OFFER_KEYS
    if is_offer:
        fresh = [f for f in reliable if now - f.retrieved_at <= policy.price_freshness]
        if not fresh:
            newest = max(f.retrieved_at for f in reliable)
            return RequirementCheck(
                **base, verdict=Verdict.STALE, observed=[f.value for f in reliable], evidence_ids=[f.id for f in reliable],
                unverified_evidence_ids=unverified,
                detail=f"Latest price was checked {newest.isoformat()}; it must be refreshed before it can decide anything.",
            )
        reliable = fresh

    results = [(f, compare(req.operator, f.value, req.value)) for f in reliable]
    comparable = [(f, r) for f, r in results if r is not None]
    if not comparable:
        return RequirementCheck(**base, verdict=Verdict.UNKNOWN, observed=[f.value for f in reliable], evidence_ids=[f.id for f in reliable],
                                unverified_evidence_ids=unverified, detail="Evidence value cannot be compared with the requirement.")
    ev = [f.id for f, _ in comparable]
    obs = [f.value for f, _ in comparable]
    oks = [r for _, r in comparable]
    if is_offer:
        # several sellers: the requirement holds if any current offer satisfies it
        if any(oks):
            good = [f for f, r in comparable if r]
            return RequirementCheck(**base, verdict=Verdict.SATISFIED, observed=obs, evidence_ids=[f.id for f in good], unverified_evidence_ids=unverified,
                                    detail="At least one current offer satisfies the requirement.")
        return RequirementCheck(**base, verdict=Verdict.VIOLATED, observed=obs, evidence_ids=ev, unverified_evidence_ids=unverified,
                                detail="Every current offer violates the requirement.")
    if all(oks):
        return RequirementCheck(**base, verdict=Verdict.SATISFIED, observed=obs, evidence_ids=ev, unverified_evidence_ids=unverified, detail="Verified.")
    if not any(oks):
        return RequirementCheck(**base, verdict=Verdict.VIOLATED, observed=obs, evidence_ids=ev, unverified_evidence_ids=unverified, detail="Verified violation.")
    return RequirementCheck(**base, verdict=Verdict.CONFLICTING, observed=obs, evidence_ids=ev, unverified_evidence_ids=unverified,
                            detail="Reliable sources disagree in a way that changes the outcome.")


def evaluate(requirements: list[RequirementSpec], facts: list[EvidenceFact], policy: Policy, now: datetime) -> Evaluation:
    checks = [_check_requirement(r, facts, policy, now) for r in requirements]
    hard = [c for c in checks if c.kind == RequirementKind.HARD]
    if any(c.verdict == Verdict.VIOLATED for c in hard):
        state = CandidateState.ELIMINATED
    elif any(c.verdict in (Verdict.UNKNOWN, Verdict.CONFLICTING, Verdict.STALE) for c in hard):
        state = CandidateState.PENDING
    else:
        state = CandidateState.ACTIVE
    return Evaluation(checks=checks, proposed_state=state)


def preference_score(evaluation: Evaluation) -> dict[str, int]:
    prefs = [c for c in evaluation.checks if c.kind == RequirementKind.PREFERENCE]
    return {
        "satisfied": sum(c.verdict == Verdict.SATISFIED for c in prefs),
        "violated": sum(c.verdict == Verdict.VIOLATED for c in prefs),
        "unknown": sum(c.verdict not in (Verdict.SATISFIED, Verdict.VIOLATED) for c in prefs),
        "total": len(prefs),
    }
