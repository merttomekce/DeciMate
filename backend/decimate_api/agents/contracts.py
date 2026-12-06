from collections.abc import Mapping, Sequence
from typing import Literal, Protocol, TypedDict

from pydantic import AwareDatetime, BaseModel, Field, HttpUrl

from ..compatibility import CompatibilityAssessment
from ..research_models import Brief, Candidate, Evidence, EvidenceField, ShortText

SpecialistName = Literal["specifications", "prices", "experiences"]


class SpecialistUnavailable(Exception):
    """An adapter could not reach its evidence source."""


class EvidenceSpecialist(Protocol):
    def __call__(
        self, brief: Brief, candidates: tuple[Candidate, ...], /,
    ) -> Mapping[str, Sequence[Evidence]]: ...


class PreferenceFinding(BaseModel):
    id: ShortText
    candidate_id: ShortText
    preference: ShortText
    summary: ShortText
    source_url: HttpUrl
    checked_at: AwareDatetime
    passage_id: str | None = None


class ExperienceSpecialist(Protocol):
    def __call__(
        self, brief: Brief, candidates: tuple[Candidate, ...], /,
    ) -> Sequence[PreferenceFinding]: ...


class SpecialistAdapters(TypedDict, total=False):
    specifications: EvidenceSpecialist
    prices: EvidenceSpecialist
    experiences: ExperienceSpecialist


class MissingReviewEvidence(BaseModel):
    candidate_id: str
    preference: str


class SpecialistRun(BaseModel):
    name: SpecialistName
    status: Literal["completed", "unavailable"]
    candidate_ids: list[str]
    missing_review_evidence: list[MissingReviewEvidence] = Field(default_factory=list, exclude_if=lambda value: not value)


class Tradeoff(BaseModel):
    field: EvidenceField
    candidate_ids: tuple[str, str]
    values: tuple[int | float, int | float]
    description: str
    evidence_ids: list[str]


class DecisionAdvice(BaseModel):
    eligible_candidate_ids: list[str]
    pending_candidate_ids: list[str]
    incompatible_candidate_ids: list[str]
    next_step: Literal[
        "add_candidates", "compare_candidates", "verify_evidence",
        "review_candidate", "review_constraints", "review_decisions",
    ]
    tradeoffs: list[Tradeoff] = Field(default_factory=list)
    preference_findings: list[PreferenceFinding] = Field(default_factory=list)
    user_confirmation_required: Literal[True] = True


class WorkflowReport(BaseModel):
    status: Literal["awaiting_confirmation", "ready"]
    compatibility: list[CompatibilityAssessment] = Field(default_factory=list)
    advice: DecisionAdvice | None = None
    specialists: list[SpecialistRun] = Field(default_factory=list)
