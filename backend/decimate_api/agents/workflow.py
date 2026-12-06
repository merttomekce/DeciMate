from typing import Literal, NotRequired, TypedDict
from datetime import datetime

from langgraph.graph import END, START, StateGraph
from pydantic import HttpUrl

from ..compatibility import CompatibilityAssessment, assess_compatibility
from ..decisions import is_user_excluded
from ..research_models import Candidate, Constraint, Evidence, EvidenceField, Research, now
from .contracts import (
    EvidenceSpecialist, ExperienceSpecialist, MissingReviewEvidence, PreferenceFinding, SpecialistRun,
    SpecialistUnavailable, WorkflowReport,
)
from .decision_support import build_decision_advice


class WorkflowState(TypedDict):
    research: Research
    candidates: NotRequired[list[Candidate]]
    user_exclusions: NotRequired[set[str]]
    assessments: NotRequired[list[CompatibilityAssessment]]
    findings: NotRequired[list[PreferenceFinding]]
    specialists: NotRequired[list[SpecialistRun]]
    report: NotRequired[WorkflowReport]


def _unresolved(state: WorkflowState, constraint: Constraint) -> list[Candidate]:
    brief = state["research"].brief
    at = now()
    result = []
    for candidate in state["candidates"]:
        if candidate.id in state["user_exclusions"]:
            continue
        assessment = assess_compatibility(brief, candidate, at=at)
        if assessment.status == "pending" and any(
            check.constraint == constraint and check.outcome == "pending" for check in assessment.checks
        ):
            result.append(candidate)
    return result


def _validate_live_observation(item: Evidence, at: datetime) -> Evidence:
    item = Evidence.model_validate(item.model_dump())
    url = HttpUrl(item.source_url or "")
    if (item.mode != "live" or not item.id.strip() or not item.source_label.strip()
            or url.username is not None or url.password is not None
            or item.checked_at.utcoffset() is None or item.checked_at > at):
        raise ValueError("Specialist evidence needs valid live provenance.")
    if item.value is not None and not 0 < item.value < float("inf"):
        raise ValueError("Specialist evidence needs a positive, finite value when supplied.")
    if item.verification == "verified" and (item.value is None or not (item.quote or "").strip()):
        raise ValueError("Verified specialist evidence needs a value and source passage.")
    return item


def _enrich(
    state: WorkflowState,
    provider: EvidenceSpecialist,
    name: Literal["specifications", "prices"],
    constraint: Constraint,
    field: EvidenceField,
) -> dict:
    requested = _unresolved(state, constraint)
    ids = [candidate.id for candidate in requested]
    if not ids:
        return {}
    try:
        observations = provider(
            state["research"].brief.model_copy(deep=True),
            tuple(candidate.model_copy(deep=True) for candidate in requested),
        )
    except (SpecialistUnavailable, TimeoutError):
        return {"specialists": [*state["specialists"], SpecialistRun(name=name, status="unavailable", candidate_ids=ids)]}
    if any(candidate_id not in ids for candidate_id in observations):
        raise ValueError(f"{name} returned evidence for a candidate outside its request.")

    known: dict[str, tuple[str, Evidence]] = {
        evidence.id: (candidate.id, evidence)
        for candidate in state["candidates"] for evidence in candidate.evidence
    }
    at = now()
    candidates = []
    for candidate in state["candidates"]:
        additions = []
        for item in observations.get(candidate.id, ()):
            if item.field != field:
                raise ValueError(f"{name} returned evidence for an unexpected field.")
            if state["research"].mode == "model":
                item = _validate_live_observation(item, at)
            previous = known.get(item.id)
            if previous is not None and previous != (candidate.id, item):
                raise ValueError(f"{name} reused an evidence ID for a different observation.")
            if previous is None:
                known[item.id] = (candidate.id, item)
                additions.append(item.model_copy(deep=True))
        candidates.append(candidate.model_copy(update={"evidence": [*candidate.evidence, *additions]}))
    return {
        "candidates": candidates,
        "specialists": [*state["specialists"], SpecialistRun(name=name, status="completed", candidate_ids=ids)],
    }


def build_research_graph(
    *,
    specifications: EvidenceSpecialist | None = None,
    prices: EvidenceSpecialist | None = None,
    experiences: ExperienceSpecialist | None = None,
):
    """Compile the workflow. Invoke with a research snapshot and consume its report."""
    def prepare(state: WorkflowState) -> dict:
        research = state["research"]
        return {
            "candidates": [candidate.model_copy(deep=True) for candidate in research.candidates],
            "user_exclusions": {item.id for item in research.candidates if is_user_excluded(research, item)},
            "specialists": [],
            "findings": [],
        }

    def after_specifications(state: WorkflowState) -> Literal["prices", "needs_and_compatibility"]:
        return "prices" if prices is not None and _unresolved(state, "budget") else "needs_and_compatibility"

    def route_start(state: WorkflowState) -> Literal["await_brief", "specifications", "prices", "needs_and_compatibility"]:
        if not state["research"].confirmed:
            return "await_brief"
        if specifications is not None and _unresolved(state, "screen"):
            return "specifications"
        return after_specifications(state)

    def run_specifications(state: WorkflowState) -> dict:
        assert specifications is not None
        return _enrich(state, specifications, "specifications", "screen", "screen_inches")

    def run_prices(state: WorkflowState) -> dict:
        assert prices is not None
        return _enrich(state, prices, "prices", "budget", "price_try")

    def run_compatibility(state: WorkflowState) -> dict:
        at = now()
        return {"assessments": [
            assess_compatibility(state["research"].brief, candidate, at=at)
            for candidate in state["candidates"]
        ]}

    def eligible_candidates(state: WorkflowState) -> list[Candidate]:
        ids = {assessment.candidate_id for assessment in state["assessments"] if assessment.status == "eligible"}
        return [item for item in state["candidates"] if item.id in ids and item.id not in state["user_exclusions"]]

    def after_compatibility(state: WorkflowState) -> Literal["experiences", "decision_support"]:
        if experiences is not None and (state["research"].brief.preferences or state["research"].brief.use_cases) and eligible_candidates(state):
            return "experiences"
        return "decision_support"

    def run_experiences(state: WorkflowState) -> dict:
        assert experiences is not None
        brief = state["research"].brief
        candidates = eligible_candidates(state)
        ids = [candidate.id for candidate in candidates]
        try:
            results = experiences(
                brief.model_copy(deep=True),
                tuple(candidate.model_copy(deep=True) for candidate in candidates),
            )
        except (SpecialistUnavailable, TimeoutError):
            return {"specialists": [
                *state["specialists"], SpecialistRun(name="experiences", status="unavailable", candidate_ids=ids),
            ]}
        requested = list(dict.fromkeys([*brief.preferences, *brief.use_cases]))
        preferences = {preference.casefold() for preference in requested}
        at = now()
        findings = [
            item for item in results if item.candidate_id in ids
            and item.preference.casefold() in preferences and item.checked_at <= at
        ]
        covered = {(item.candidate_id, item.preference.casefold()) for item in findings}
        missing = [MissingReviewEvidence(candidate_id=cid, preference=p) for cid in ids for p in requested
                   if (cid, p.casefold()) not in covered]
        return {
            "findings": findings,
            "specialists": [
                *state["specialists"], SpecialistRun(name="experiences", status="completed", candidate_ids=ids,
                                                       missing_review_evidence=missing),
            ],
        }

    def run_decision_support(state: WorkflowState) -> dict:
        return {"report": WorkflowReport(
            status="ready",
            compatibility=state["assessments"],
            advice=build_decision_advice(
                state["candidates"], state["assessments"], state["findings"], state["user_exclusions"],
            ),
            specialists=state["specialists"],
        )}

    graph = StateGraph(WorkflowState)
    graph.add_node("prepare", prepare)
    graph.add_node("await_brief", lambda _: {"report": WorkflowReport(status="awaiting_confirmation")})
    graph.add_node("specifications", run_specifications)
    graph.add_node("prices", run_prices)
    graph.add_node("needs_and_compatibility", run_compatibility)
    graph.add_node("experiences", run_experiences)
    graph.add_node("decision_support", run_decision_support)
    graph.add_edge(START, "prepare")
    graph.add_conditional_edges("prepare", route_start)
    graph.add_conditional_edges("specifications", after_specifications)
    graph.add_edge("prices", "needs_and_compatibility")
    graph.add_conditional_edges("needs_and_compatibility", after_compatibility)
    graph.add_edge("experiences", "decision_support")
    graph.add_edge("decision_support", END)
    graph.add_edge("await_brief", END)
    return graph.compile()
