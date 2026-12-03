from itertools import combinations

from ..compatibility import CompatibilityAssessment, resolve_observation
from ..research_models import Candidate, EvidenceField, now
from .contracts import DecisionAdvice, PreferenceFinding, Tradeoff


def _tradeoffs(candidates: list[Candidate]) -> list[Tradeoff]:
    at = now()
    options = sorted(candidates, key=lambda item: item.status != "shortlisted")[:3]
    tradeoffs = []
    metrics: tuple[EvidenceField, ...] = ("price_try", "screen_inches")
    for left, right in combinations(options, 2):
        for field in metrics:
            first = resolve_observation(left, field, at=at)
            second = resolve_observation(right, field, at=at)
            if first.value is None or second.value is None or first.value == second.value:
                continue
            lower, higher = (left, right) if first.value < second.value else (right, left)
            difference = abs(first.value - second.value)
            description = (
                f"{lower.name} costs {difference:,.0f} TL less than {higher.name}."
                if field == "price_try"
                else f"{higher.name} has a {difference:g} in larger screen than {lower.name}."
            )
            tradeoffs.append(Tradeoff(
                field=field,
                candidate_ids=(left.id, right.id),
                values=(first.value, second.value),
                description=description,
                evidence_ids=[*first.evidence_ids, *second.evidence_ids],
            ))
    return tradeoffs


def build_decision_advice(
    candidates: list[Candidate],
    assessments: list[CompatibilityAssessment],
    findings: list[PreferenceFinding],
    user_exclusions: set[str],
) -> DecisionAdvice:
    statuses = {item.candidate_id: item.status for item in assessments}
    visible = [candidate for candidate in candidates if candidate.id not in user_exclusions]
    eligible = [candidate for candidate in visible if statuses[candidate.id] == "eligible"]
    pending = [candidate.id for candidate in visible if statuses[candidate.id] == "pending"]
    incompatible = [item.candidate_id for item in assessments if item.status == "incompatible"]
    if not candidates:
        next_step = "add_candidates"
    elif len(eligible) >= 2:
        next_step = "compare_candidates"
    elif pending:
        next_step = "verify_evidence"
    elif eligible:
        next_step = "review_candidate"
    elif incompatible:
        next_step = "review_constraints"
    else:
        next_step = "review_decisions"
    eligible_ids = [item.id for item in eligible]
    return DecisionAdvice(
        eligible_candidate_ids=eligible_ids,
        pending_candidate_ids=pending,
        incompatible_candidate_ids=incompatible,
        next_step=next_step,
        tradeoffs=_tradeoffs(eligible),
        preference_findings=[finding for finding in findings if finding.candidate_id in eligible_ids],
    )
