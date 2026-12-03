"""Pure data structures shared by the discovery pipeline (no DB, no network)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class RawSpec(BaseModel):
    label: str
    value: str
    origin: Literal["structured", "description_text", "api"] = "structured"


class RawOffer(BaseModel):
    price: float | None = None
    currency: str = "TRY"
    seller: str | None = None
    url: str | None = None
    availability: str | None = None
    condition: str | None = None


class RawListing(BaseModel):
    """What an adapter extracted from a page, before any normalization."""

    source_key: str
    source_name: str = ""
    name: str
    url: str
    page_url: str  # the page the data was read from (provenance)
    image_url: str | None = None
    brand: str | None = None
    model: str | None = None
    gtin: str | None = None
    sku: str | None = None
    description: str | None = None
    specs: list[RawSpec] = Field(default_factory=list)
    offers: list[RawOffer] = Field(default_factory=list)
    retrieved_at: datetime
    detail_level: Literal["listing", "detail"] = "listing"
    source_type: Literal["retailer", "manufacturer", "review", "other"] = "retailer"
    aggregator: bool = False  # data observed through a price-comparison site


class PlanStep(BaseModel):
    source_key: str
    method: Literal["category_listing", "keyword_search", "api_search"]
    category: str
    paths: list[str] = Field(default_factory=list)
    queries: list[str] = Field(default_factory=list)
    max_pages: int = 1
    filters: dict[str, Any] = Field(default_factory=dict)  # server-side filters this source declared support for
    detail_limit: int = 6


class SkippedSource(BaseModel):
    source_key: str
    reason: str


class ResearchPlan(BaseModel):
    category: str
    category_known: bool
    attributes_of_interest: list[str]
    hard_attributes: list[str]
    preference_attributes: list[str]
    queries: list[str]
    steps: list[PlanStep]
    skipped: list[SkippedSource] = Field(default_factory=list)


class SpecValue(BaseModel):
    key: str
    value: Any
    unit: str | None = None
    raw_label: str
    raw_value: str
    source_key: str
    source_url: str
    retrieved_at: datetime
    mapping: Literal["alias", "ai", "feature_flag"] = "alias"


class OfferValue(BaseModel):
    price_try: float
    seller: str | None = None
    offer_url: str | None = None
    availability: str | None = None
    source_key: str
    observed_on: str  # page where the offer was read
    retrieved_at: datetime
    aggregator: bool = False


class SourceLink(BaseModel):
    source_key: str
    source_name: str
    url: str


class UnmappedField(BaseModel):
    source_key: str
    label: str
    value: str


class NormalizedProduct(BaseModel):
    name: str
    brand: str | None = None
    model: str | None = None
    gtin: str | None = None
    image_url: str | None = None
    category: str
    specs: list[SpecValue] = Field(default_factory=list)
    offers: list[OfferValue] = Field(default_factory=list)
    links: list[SourceLink] = Field(default_factory=list)
    unmapped: list[UnmappedField] = Field(default_factory=list)
    source_keys: list[str] = Field(default_factory=list)
    aggregator: bool = False
    irrelevant_labels: list[str] = Field(default_factory=list)
    missing_attributes: list[str] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)  # attribute keys where sources disagree


class SourceReport(BaseModel):
    source_key: str
    status: str
    method: str | None = None
    requests_made: int = 0
    listings_found: int = 0
    details_fetched: int = 0
    error: str | None = None
    notes: list[str] = Field(default_factory=list)


class DiscoveryReport(BaseModel):
    plan: ResearchPlan | None = None
    sources: list[SourceReport] = Field(default_factory=list)
    products_extracted: int = 0
    merged_products: int = 0
    candidates_created: int = 0
    candidates_updated: int = 0
    evidence_added: int = 0
    duplicates_merged: int = 0
    conflicts_flagged: int = 0
    ai_used: bool = False
    ai_warnings: list[str] = Field(default_factory=list)
    unmapped_labels: int = 0
    notes: list[str] = Field(default_factory=list)
