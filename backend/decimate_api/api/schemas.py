"""Versioned API contract (v1). Plain Pydantic models; nothing here knows about React or React Flow."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ..domain.enums import EvidenceKind, Operator, RequirementKind, SourceType


class Open(BaseModel):
    model_config = ConfigDict(extra="allow")


# ------------------------------------------------------------------ requests
class SessionCreate(BaseModel):
    title: str | None = Field(None, max_length=200)


class MessageIn(BaseModel):
    content: str = Field(min_length=1, max_length=4000)


class RequirementIn(BaseModel):
    attribute: str = Field(min_length=1, max_length=80, description="Canonical key such as price_try, screen_size_in, hdmi_2_1, or any snake_case attribute")
    label: str = ""
    kind: RequirementKind
    operator: Operator
    value: Any = None
    unit: str | None = None
    rationale: str = ""


class RequirementPatch(BaseModel):
    kind: RequirementKind | None = None
    operator: Operator | None = None
    value: Any = None
    unit: str | None = None
    label: str | None = None
    rationale: str | None = None


class BriefPatch(BaseModel):
    category: str | None = None
    usage: list[str] | None = None
    notes: list[str] | None = None


class ResearchStart(BaseModel):
    task: Literal["initial_research", "add_urls", "refresh_prices", "investigate", "explain"] = "initial_research"
    urls: list[str] = Field(default_factory=list, max_length=10)
    candidate_ids: list[str] = Field(default_factory=list)


class UrlsIn(BaseModel):
    urls: list[str] = Field(min_length=1, max_length=10)


class CandidateCreate(BaseModel):
    name: str = Field(min_length=2, max_length=300)
    brand: str | None = None
    model: str | None = None
    product_url: str | None = None


class EvidenceCreate(BaseModel):
    kind: EvidenceKind = EvidenceKind.SPEC
    key: str
    value: Any
    unit: str | None = None
    source_type: SourceType = SourceType.USER_PROVIDED
    source_url: str | None = None
    source_name: str | None = None
    passage: str | None = None
    confidence: float = Field(0.85, ge=0, le=1)
    retrieved_at: datetime | None = None


class DecisionIn(BaseModel):
    action: Literal["eliminate", "shortlist", "unshortlist", "reopen"]
    reason: str = ""
    requirement_ids: list[str] = Field(default_factory=list)


class ReasonIn(BaseModel):
    reason: str = ""


class LLMConfigIn(BaseModel):
    mode: Literal["local", "cloud"]
    model: str = Field(min_length=1, max_length=200)
    provider: str | None = Field(None, description="Cloud only: openai, anthropic, gemini, xai, openrouter, deepseek, mistral, groq, together_ai, moonshot")
    base_url: str | None = Field(None, description="Local only: OpenAI-compatible endpoint reachable from the backend, e.g. http://localhost:11434/v1")
    api_key: str | None = Field(None, repr=False, description="Kept in server memory for this session only")


# ------------------------------------------------------------------ responses
class RequirementOut(Open):
    id: str
    attribute: str
    label: str
    kind: RequirementKind
    operator: Operator
    value: Any = None
    unit: str | None = None
    rationale: str = ""
    quote: str | None = None
    source: str
    description: str


class BriefOut(Open):
    research_id: str
    revision: int
    confirmed: bool
    confirmed_revision: int | None = None
    category: str | None = None
    usage: list[str] = []
    budget: dict[str, Any] | None = None
    hard_constraints: list[RequirementOut] = []
    preferences: list[RequirementOut] = []
    unresolved: list[dict[str, Any]] = []
    notes: list[str] = []


class SessionOut(BaseModel):
    id: str
    title: str
    category: str | None = None
    brief_confirmed: bool
    brief_revision: int
    candidate_count: int = 0
    created_at: datetime
    updated_at: datetime


class MessageOut(BaseModel):
    id: str
    role: str
    content: str
    meta: dict[str, Any] = {}
    created_at: datetime


class ChatOut(BaseModel):
    reply: str
    questions: list[dict[str, str]]
    ready_to_confirm: bool = False
    brief: BriefOut


class EvidenceOut(Open):
    id: str
    candidate_id: str
    kind: str
    key: str
    value: Any = None
    unit: str | None = None
    source_type: str
    source_url: str | None = None
    passage: str | None = None
    confidence: float
    retrieved_at: datetime
    time_sensitive: bool
    stale: bool
    freshness: Literal["current", "historical", "n/a"]


class DecisionEventOut(BaseModel):
    id: str
    seq: int
    candidate_id: str
    kind: str
    actor: str
    from_state: str | None
    to_state: str
    reason: str
    requirement_ids: list[str]
    evidence_ids: list[str]
    brief_revision: int
    reverses_event_id: str | None
    suggestion_id: str | None
    reversed: bool
    created_at: datetime


class CandidateOut(Open):
    id: str
    name: str
    brand: str | None = None
    model: str | None = None
    state: Literal["active", "pending", "eliminated", "shortlisted"]
    product_url: str | None = None
    state_reason: str = ""
    reversible_event_id: str | None = None
    price: dict[str, Any] | None = None
    specs: dict[str, Any] = {}
    pending_suggestion_id: str | None = None
    pending_details: dict[str, Any] | None = None


class DecisionResult(BaseModel):
    candidate: CandidateOut
    events: list[DecisionEventOut]
    blockers: dict[str, Any]


class SuggestionOut(BaseModel):
    id: str
    candidate_id: str
    requirement_ids: list[str]
    evidence_ids: list[str] = []
    rationale: str
    status: str
    created_at: datetime


class MapNode(BaseModel):
    id: str
    type: Literal["brief", "requirement", "candidate", "decision", "evidence"]
    label: str
    state: str
    data: dict[str, Any] = {}


class MapEdge(BaseModel):
    id: str
    source: str
    target: str
    relation: Literal["defines", "considers", "decided", "based_on", "supported_by", "reverses"]


class DecisionMapOut(BaseModel):
    version: int
    research_id: str
    brief_revision: int
    generated_at: datetime
    nodes: list[MapNode]
    edges: list[MapEdge]


class RunOut(BaseModel):
    id: str
    research_id: str
    task: str
    status: str
    summary: dict[str, Any] = {}
    started_at: datetime
    finished_at: datetime | None = None


class AdminLoginIn(BaseModel):
    token: str | None = Field(None, repr=False)
    username: str | None = None
    password: str | None = Field(None, repr=False)


class SourceCreateIn(BaseModel):
    key: str = Field(min_length=2, max_length=40)
    name: str = Field(min_length=1, max_length=120)
    base_url: str = Field(min_length=8, max_length=300)
    adapter: str = "generic_structured"
    enabled: bool = False
    categories: list[str] = Field(default_factory=lambda: ["*"])
    config: dict[str, Any] = Field(default_factory=dict)
    notes: str = ""


class SourceUpdateIn(BaseModel):
    name: str | None = None
    base_url: str | None = None
    adapter: str | None = None
    enabled: bool | None = None
    categories: list[str] | None = None
    config: dict[str, Any] | None = None
    notes: str | None = None
    clear_cooldown: bool = False


class SourceTestIn(BaseModel):
    category: str = "tv"
    query: str | None = None


class LLMStatusOut(BaseModel):
    connected: bool
    mode: str | None = None
    provider: str | None = None
    model: str | None = None
    base_url: str | None = None
    has_api_key: bool = False
    capabilities: dict[str, Any] = {}
    warnings: list[str] = []
    session_expires_in_seconds: int | None = None


class ErrorBody(BaseModel):
    code: str
    message: str
    details: dict[str, Any] = {}


class ErrorOut(BaseModel):
    error: ErrorBody
