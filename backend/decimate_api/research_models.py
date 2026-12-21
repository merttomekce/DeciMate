from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import AwareDatetime, BaseModel, Field, HttpUrl, StringConstraints, computed_field, field_validator, model_validator

_CANONICAL_CATEGORY_ALIASES = {
    "tv": "television",
    "tvs": "television",
    "television": "television",
    "televisions": "television",
    "televizyon": "television",
    "laptop": "laptop",
    "laptops": "laptop",
    "notebook": "laptop",
    "notebooks": "laptop",
    "dizüstü": "laptop",
    "dizustu": "laptop",
    "dizüstü bilgisayar": "laptop",
    "dizustu bilgisayar": "laptop",
    "laptoplar": "laptop",
    "monitor": "monitor",
    "monitors": "monitor",
    "monitör": "monitor",
    "headphone": "headphones",
    "headphones": "headphones",
    "earbud": "headphones",
    "earbuds": "headphones",
    "kulaklık": "headphones",
    "kulaklik": "headphones",
    "kulaklığı": "headphones",
    "phone": "smartphone",
    "phones": "smartphone",
    "smartphone": "smartphone",
    "smartphones": "smartphone",
    "telefon": "smartphone",
    "cep telefonu": "smartphone",
    "akıllı telefon": "smartphone",
    "akilli telefon": "smartphone",
}
_EMPTY_CATEGORY_TOKENS = {"", "other", "unknown", "product", "item", "ürün", "urun", "none", "n/a"}


def normalize_category_name(value: object) -> str:
    if value is None:
        return "other"
    text = " ".join(str(value).strip().split()).casefold()
    if not text or text in _EMPTY_CATEGORY_TOKENS:
        return "other"
    return _CANONICAL_CATEGORY_ALIASES.get(text, text[:80])


Category = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
CandidateStatus = Literal["active", "pending", "eliminated", "shortlisted"]
Constraint = Literal["budget", "screen", "requirements"]
EvidenceField = Literal["price_try", "screen_inches"]
EventKind = Literal[
    "brief_confirmed", "brief_changed", "research_completed", "candidate_added", "candidate_evaluated",
    "evidence_collected",
    "user_eliminated", "user_shortlisted", "user_matched", "decision_reversed",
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

    @model_validator(mode="after")
    def categorical_brand(self):
        # Brand identity never has a minimum or maximum, even on older model replies.
        if self.name.casefold() in {"brand", "marka", "markası"}:
            self.name = "Brand"
            self.comparison = "match"
        return self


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
    def normalize_category(cls, value: object) -> str:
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
    requested_value: str | None = None
    detected_value: str | None = None
    result: Literal["MATCH", "UNKNOWN", "CONTRADICT"] | None = None
    evaluated_at: datetime = Field(default_factory=now)

    @model_validator(mode="after")
    def _sync_result(self) -> "RequirementEvaluation":
        if self.result is None:
            self.result = {
                "pass": "MATCH",
                "pending": "UNKNOWN",
                "fail": "CONTRADICT",
            }[self.outcome]
        return self


class SourceDocument(BaseModel):
    source_url: HttpUrl
    model_code: ShortText
    kind: Literal["review", "rating", "offer", "specification"]
    mode: Literal["fixture", "manual", "live"]
    checked_at: AwareDatetime
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class SourcePassage(BaseModel):
    id: str
    document_id: str
    candidate_id: str
    model_code: str
    source_url: HttpUrl
    kind: Literal["review", "rating", "offer", "specification"]
    mode: Literal["fixture", "manual", "live"]
    checked_at: AwareDatetime
    position: int
    text: str


DISCOVERY_SOURCE_NAMES: dict[str, str] = {
    "akakce": "Akakçe",
    "fiyatgetir": "Fiyatgetir",
    "amazon_tr": "Amazon Türkiye",
    "gratis": "Gratis Türkiye",
    "rossmann_tr": "Rossmann Türkiye",
    "eveshop_tr": "Eve Shop",
}
COMPARISON_SOURCE_NAMES: set[str] = {"akakçe", "akakce", "fiyatgetir"}


def normalize_availability_label(value: str | None) -> str | None:
    if not value:
        return None
    text = value.strip()
    if not text:
        return None
    low = text.casefold()
    # Map schema.org URIs and raw tokens to clean user-facing labels.
    if low.endswith("/instock") or low in ("instock", "in stock", "in_stock", "stokta", "available"):
        return "In stock"
    if low.endswith("/outofstock") or low.endswith("/soldout") or low in ("outofstock", "out of stock", "out_of_stock", "soldout", "sold out", "stokta yok", "tükendi"):
        return "Out of stock"
    if low.endswith("/limitedavailability") or low in ("limitedavailability", "limited stock", "sınırlı stok"):
        return "Limited stock"
    if low.endswith("/preorder") or low in ("preorder", "pre-order", "ön sipariş"):
        return "Pre-order"
    if "stokta" in low and "yok" not in low:
        return "In stock"
    if low.startswith(("http://", "https://")) or "schema.org" in low:
        return None
    return text[:60]


class CandidateOffer(BaseModel):
    retailer_name: ShortText
    price_try: float
    retailer_product_url: str | None = None
    original_offer_url: str | None = None
    discovery_source: ShortText | None = None
    availability: ShortText | None = None
    is_direct: bool = False


class Candidate(BaseModel):
    id: str
    listing_id: str | None = None
    withdrawn: bool = False
    name: str
    note: str
    model_code: ShortText | None = None
    brand: ShortText | None = None
    gtin: str | None = None
    image_url: str | None = None
    seller: ShortText | None = None
    product_url: str | None = None
    source_name: ShortText | None = None
    discovery_source: ShortText | None = None
    discovery_sources: list[ShortText] = Field(default_factory=list)
    retailer_name: ShortText | None = None
    retailer_product_url: str | None = None
    comparison_product_url: str | None = None
    original_offer_url: str | None = None
    offers: list[CandidateOffer] = Field(default_factory=list)
    category: Category | None = None
    currency: str = "TRY"
    original_price_try: float | None = None
    discount_pct: float | None = None
    variants: list[str] = Field(default_factory=list)
    availability: ShortText | None = None
    source_urls: list[str] = Field(default_factory=list)
    evidence: list[Evidence]
    attributes: list[AttributeEvidence] = Field(default_factory=list)
    evaluations: list[RequirementEvaluation] = Field(default_factory=list)
    preference_matches: list[ShortText] = Field(default_factory=list)
    review_summary: str | None = None
    overall_review_sentiment: Literal["positive", "mixed", "negative"] | None = None
    average_review_rating: float | None = Field(default=None, ge=0, le=5)
    review_count: int | None = Field(default=None, ge=0)
    positive_aspects: list[ShortText] = Field(default_factory=list)
    negative_aspects: list[ShortText] = Field(default_factory=list)
    common_complaints: list[ShortText] = Field(default_factory=list)
    review_analysis_confidence: float | None = Field(default=None, ge=0, le=1)
    status: CandidateStatus = "active"
    failed_constraints: list[Constraint] = Field(default_factory=list)
    reason: str = ""
    can_undo: bool = False
    on_shortlist: bool = False
    dismissed: bool = False
    manual_decision: Literal["match", "exclude"] | None = None

    @computed_field
    @property
    def evaluation_status(self) -> Literal["MATCH", "PENDING", "EXCLUDE"] | None:
        if self.status == "eliminated":
            return "EXCLUDE"
        if self.status == "pending":
            return "PENDING"
        if self.status in ("active", "shortlisted"):
            return "MATCH" if any(ev.kind == "hard" for ev in self.evaluations) else None
        return None

    @model_validator(mode="after")
    def _sync_provenance_and_availability(self) -> "Candidate":
        self.availability = normalize_availability_label(self.availability)
        if not self.discovery_source and self.source_name:
            self.discovery_source = DISCOVERY_SOURCE_NAMES.get(self.source_name.casefold(), self.source_name)
        if self.discovery_source:
            self.discovery_source = DISCOVERY_SOURCE_NAMES.get(self.discovery_source.casefold(), self.discovery_source)
            self.source_name = self.discovery_source
            if self.discovery_source not in self.discovery_sources:
                self.discovery_sources = [self.discovery_source, *self.discovery_sources]
        if self.retailer_name:
            self.seller = self.retailer_name
        elif self.seller and self.seller.casefold() in COMPARISON_SOURCE_NAMES:
            self.seller = None
        if not self.listing_id and (self.retailer_product_url or self.comparison_product_url):
            self.product_url = self.retailer_product_url or self.comparison_product_url
        return self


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
    budget_conversion: str | None = None
    result_source: Literal["all", "used", "other"] = "all"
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
    discovery_turn_count: int | None = Field(default=None, ge=0)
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
    def normalize_category(cls, value: object) -> str:
        return normalize_category_name(value)


class DecisionRequest(BaseModel):
    action: Literal["eliminate", "shortlist", "match", "undo"]
    reason: ShortText | None = None

    @model_validator(mode="after")
    def require_reason(self) -> "DecisionRequest":
        if self.action == "eliminate" and self.reason is None:
            self.reason = "Excluded by user."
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
