from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import (
    AwareDatetime,
    BaseModel,
    Field,
    HttpUrl,
    StringConstraints,
    computed_field,
    field_validator,
    model_validator,
)

Category = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]

_CANONICAL_CATEGORY_ALIASES: dict[str, str] = {
    "tv": "television",
    "tvs": "television",
    "television": "television",
    "televisions": "television",
    "televizyon": "television",
    "smart tv": "television",
    "akilli tv": "television",
    "akıllı tv": "television",
    "laptop": "laptop",
    "laptops": "laptop",
    "notebook": "laptop",
    "notebooks": "laptop",
    "dizustu": "laptop",
    "dizüstü": "laptop",
    "dizustu bilgisayar": "laptop",
    "dizüstü bilgisayar": "laptop",
    "monitor": "monitor",
    "monitors": "monitor",
    "monitör": "monitor",
    "headphones": "headphones",
    "headphone": "headphones",
    "earbuds": "headphones",
    "earbud": "headphones",
    "earphones": "headphones",
    "kulaklik": "headphones",
    "kulaklık": "headphones",
    "smartphone": "smartphone",
    "smartphones": "smartphone",
    "phone": "smartphone",
    "phones": "smartphone",
    "cep telefonu": "smartphone",
    "akilli telefon": "smartphone",
    "akıllı telefon": "smartphone",
    "telefon": "smartphone",
}

_EMPTY_CATEGORY_PLACEHOLDERS = {
    "",
    "other",
    "diğer",
    "diger",
    "unknown",
    "none",
    "null",
    "n/a",
    "na",
    "product",
    "products",
    "item",
    "device",
    "ürün",
    "urun",
    "cihaz",
    "something",
    "anything",
    "bir şey",
    "bir sey",
}


def normalize_category_name(raw: object) -> str:
    """Normalize arbitrary English/Turkish category labels while collapsing placeholder terms to 'other'."""
    if not isinstance(raw, str):
        return "other"
    cleaned = " ".join(raw.strip().split())
    if not cleaned:
        return "other"
    folded = cleaned.casefold()
    if folded in _EMPTY_CATEGORY_PLACEHOLDERS:
        return "other"
    canonical = _CANONICAL_CATEGORY_ALIASES.get(folded)
    if canonical is not None:
        return canonical
    return folded[:80]
CandidateStatus = Literal["active", "pending", "eliminated", "shortlisted"]
Constraint = Literal["budget", "screen", "requirements"]
EvidenceField = Literal["price_try", "screen_inches"]
EventKind = Literal[
    "brief_confirmed", "brief_changed", "research_completed", "candidate_added", "candidate_evaluated",
    "evidence_collected",
    "user_eliminated", "user_shortlisted", "decision_reversed",
    "final_selected", "final_cleared",
]
NeedsField = Literal["category", "budget", "screen", "model", "revision"]
MAX_NEEDS_TURNS = 12
MAX_CONVERSATION_TURNS = 80
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=240)]
AttributeName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


def now() -> datetime:
    return datetime.now(UTC)


def new_id() -> str:
    return uuid4().hex


class ResearchRequest(BaseModel):
    request: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2_000)]
    test: bool = False


class NeedsAnswer(BaseModel):
    turn_count: int = Field(ge=0, le=MAX_CONVERSATION_TURNS)
    answer: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2_000)] | None = None
    brief_version: int | None = Field(default=None, ge=0)


class NeedsTurn(BaseModel):
    field: NeedsField
    question: str | None
    answer: str | None
    response: str | None = None


class Requirement(BaseModel):
    name: AttributeName
    value: ShortText
    required: bool = False
    comparison: Literal["match", "at_most", "at_least"] = "match"


class Brief(BaseModel):
    category: Category = "other"
    min_budget_try: int | None = Field(default=None, gt=0, le=100_000_000)
    budget_try: int | None = Field(default=None, gt=0, le=100_000_000)
    min_screen_inches: float | None = Field(default=None, gt=0, le=200)
    preferences: list[ShortText] = Field(default_factory=list, max_length=12)
    use_cases: list[ShortText] = Field(default_factory=list, max_length=12)
    requirements: list[Requirement] = Field(default_factory=list, max_length=20)

    @field_validator("category", mode="before")
    @classmethod
    def _normalize_category(cls, value: object) -> str:
        return normalize_category_name(value)


class NeedsReading(BaseModel):
    extracted: Brief
    applied: Brief
    budget_clarification: bool = False


class Evidence(BaseModel):
    id: str
    field: EvidenceField
    value: int | float | None
    verification: Literal["verified", "inferred", "unverified", "unknown", "conflicting"]
    source_label: str
    source_url: str | None = None
    quote: str | None = None
    checked_at: datetime
    mode: Literal["fixture", "manual", "live"]
    raw_value: str | None = None
    unit: str | None = None
    source_id: str | None = None
    confidence: float | None = None


class AttributeEvidence(BaseModel):
    id: str
    name: AttributeName
    value: ShortText
    verification: Literal["verified", "inferred", "unverified", "conflicting"]
    source_label: str
    source_url: str | None = None
    quote: str | None = None
    key: str | None = None
    raw_name: str | None = None
    raw_value: str | None = None
    normalized_value: float | str | bool | None = None
    unit: str | None = None
    source_id: str | None = None
    checked_at: datetime | None = None
    confidence: float | None = None


class RequirementEvaluation(BaseModel):
    requirement: str
    kind: Literal["hard", "preference"]
    outcome: Literal["pass", "fail", "pending"]
    explanation: str
    evidence_ids: list[str] = Field(default_factory=list)
    source_urls: list[str] = Field(default_factory=list)
    missing_information: str | None = None
    evaluated_at: datetime = Field(default_factory=now)


class SourceDocument(BaseModel):
    source_url: HttpUrl
    model_code: ShortText
    kind: Literal["review", "offer", "specification"]
    mode: Literal["fixture", "manual", "live"]
    checked_at: AwareDatetime
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class SourcePassage(BaseModel):
    id: str
    document_id: str
    candidate_id: str
    model_code: str
    source_url: HttpUrl
    kind: Literal["review", "offer", "specification"]
    mode: Literal["fixture", "manual", "live"]
    checked_at: AwareDatetime
    position: int
    text: str


class Candidate(BaseModel):
    id: str
    name: str
    note: str
    model_code: ShortText | None = None
    brand: ShortText | None = None
    gtin: str | None = None
    image_url: str | None = None
    seller: ShortText | None = None
    product_url: str | None = None
    source_urls: list[str] = Field(default_factory=list)
    evidence: list[Evidence]
    attributes: list[AttributeEvidence] = Field(default_factory=list)
    evaluations: list[RequirementEvaluation] = Field(default_factory=list)
    preference_matches: list[ShortText] = Field(default_factory=list)
    status: CandidateStatus = "active"
    failed_constraints: list[Constraint] = Field(default_factory=list)
    reason: str = ""
    can_undo: bool = False
    on_shortlist: bool = False
    dismissed: bool = False


class DecisionEvent(BaseModel):
    id: str = Field(default_factory=new_id)
    at: datetime = Field(default_factory=now)
    kind: EventKind
    reason: str
    candidate_id: str | None = None
    previous_status: CandidateStatus | None = None
    status: CandidateStatus | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    reverses: str | None = None
    brief: Brief | None = None


class Research(BaseModel):
    id: str = Field(default_factory=new_id)
    request: str
    mode: Literal["demo", "model"] = "demo"
    test: bool = False
    brief: Brief
    follow_up: str | None = None
    needs_field: NeedsField | None = None
    needs_turns: list[NeedsTurn] = Field(default_factory=list, max_length=MAX_CONVERSATION_TURNS)
    needs_readings: list[NeedsReading] = Field(default_factory=list, max_length=MAX_CONVERSATION_TURNS + 1)
    budget_clarification: bool = False
    pending_brief: Brief | None = None
    brief_version: int = 0
    confirmed: bool = False
    researched: bool = False
    refresh_pending: bool = False
    candidates: list[Candidate] = Field(default_factory=list)
    history: list[DecisionEvent] = Field(default_factory=list)
    selection: str | None = None
    title: str = ""
    discovery_status: Literal["idle", "running", "completed", "failed"] = "idle"
    discovery_job_id: str | None = None
    discovery_error: str | None = None

    @computed_field
    @property
    def needs_exhausted(self) -> bool:
        limit = MAX_CONVERSATION_TURNS if self.confirmed else MAX_NEEDS_TURNS
        return len(self.needs_turns) >= limit

    @model_validator(mode="after")
    def restore_legacy_choices(self) -> "Research":
        if all("on_shortlist" in item.model_fields_set for item in self.candidates):
            return self
        reversed_ids = {event.reverses for event in self.history if event.reverses}
        choices = {
            event.candidate_id: event.kind for event in self.history
            if event.kind in ("user_eliminated", "user_shortlisted") and event.id not in reversed_ids
        }
        for item in self.candidates:
            if "on_shortlist" not in item.model_fields_set:
                item.on_shortlist = choices.get(item.id) == "user_shortlisted" or item.status == "shortlisted"
                item.dismissed = choices.get(item.id) == "user_eliminated"
        return self


class ResearchSummary(BaseModel):
    id: str
    request: str
    category: Category
    shortlisted: int = 0

    @field_validator("category", mode="before")
    @classmethod
    def _normalize_summary_category(cls, value: object) -> str:
        return normalize_category_name(value)


class DecisionRequest(BaseModel):
    action: Literal["eliminate", "shortlist", "undo"]
    reason: ShortText | None = None

    @model_validator(mode="after")
    def require_reason(self) -> "DecisionRequest":
        if self.action == "eliminate" and self.reason is None:
            raise ValueError("Give a reason for eliminating a candidate.")
        return self


class SelectionRequest(BaseModel):
    candidate_id: str | None


class ManualCandidateRequest(BaseModel):
    name: ShortText
    model_code: ShortText | None = None
    source_url: HttpUrl
    price_try: int | None = Field(default=None, gt=0, le=100_000_000)
    screen_inches: float | None = Field(default=None, gt=0, le=200)
    note: ShortText | None = None
    source_checked: bool = False
