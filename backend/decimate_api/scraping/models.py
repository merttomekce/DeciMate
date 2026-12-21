"""Pure Pydantic data structures shared across planners, adapters, normalizers, matchers, and engine."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from ..research_models import SourceDocument

# Centralized discovery pagination & result caps (configurable per source via source.config)
DEFAULT_MAX_PAGES_PER_SOURCE = 2
MAX_PAGES_CAP = 3
DEFAULT_MAX_PRODUCTS_PER_SOURCE = 12
MAX_PRODUCTS_PER_SOURCE_CAP = 25
DEFAULT_DETAIL_LIMIT_PER_SOURCE = 5
DEFAULT_OVERALL_RESULT_LIMIT = 45


class RawSpec(BaseModel):
    label: str
    value: str
    origin: Literal["structured", "description_text", "api"] = "structured"


class RawOffer(BaseModel):
    price: float | None = None
    original_price: float | None = None
    discount_pct: float | None = None
    currency: str = "TRY"
    seller: str | None = None
    url: str | None = None
    original_url: str | None = None
    redirect_type: str | None = None
    availability: str | None = None


class RawReview(BaseModel):
    url: str
    model_code: str
    text: str
    rating: float | None = None
    author: str | None = None
    date: str | None = None
    title: str | None = None
    verified_purchase: bool | None = None
    checked_at: datetime | None = None


class RawProductListing(BaseModel):
    source_key: str
    source_name: str
    name: str
    url: str
    page_url: str
    image_url: str | None = None
    brand: str | None = None
    model_code: str | None = None
    gtin: str | None = None
    category_hint: str | None = None
    variants: list[str] = Field(default_factory=list)
    availability: str | None = None
    description: str | None = None
    specs: list[RawSpec] = Field(default_factory=list)
    offers: list[RawOffer] = Field(default_factory=list)
    reviews: list[RawReview] = Field(default_factory=list)
    average_rating: float | None = None
    review_count: int | None = None
    retrieved_at: datetime
    detail_level: Literal["listing", "detail"] = "listing"
    aggregator: bool = False


class SourcePlanStep(BaseModel):
    source_key: str
    adapter: str
    method: Literal["category_listing", "keyword_search", "api_search"]
    scraping_strategy: Literal["general", "site_specific", "official_api"] = "site_specific"
    category: str
    paths: list[str] = Field(default_factory=list)
    queries: list[str] = Field(default_factory=list)
    filters: dict[str, Any] = Field(default_factory=dict)
    max_pages: int = DEFAULT_MAX_PAGES_PER_SOURCE
    max_products: int = DEFAULT_MAX_PRODUCTS_PER_SOURCE
    detail_limit: int = DEFAULT_DETAIL_LIMIT_PER_SOURCE


class SkippedSourceInfo(BaseModel):
    source_key: str
    reason: str


class DiscoveryPlan(BaseModel):
    category: str
    target_attributes: list[str]
    queries: list[str]
    steps: list[SourcePlanStep]
    skipped: list[SkippedSourceInfo] = Field(default_factory=list)


class NormalizedSpec(BaseModel):
    key: str
    display_label: str
    display_value: str
    normalized_value: float | str | bool | None = None
    unit: str | None = None
    raw_name: str
    raw_value: str
    source_id: str
    source_label: str
    source_url: str
    checked_at: datetime
    verification: Literal["verified", "inferred", "conflicting"] = "verified"
    confidence: float = 0.85


class NormalizedOffer(BaseModel):
    price_try: float
    original_price_try: float | None = None
    discount_pct: float | None = None
    raw_value: str
    seller: str | None = None
    offer_url: str | None = None
    original_offer_url: str | None = None
    redirect_type: str | None = None
    source_id: str
    source_label: str
    discovery_source: str | None = None
    is_direct_retailer_url: bool = False
    observed_on: str
    checked_at: datetime
    verification: Literal["verified", "conflicting"] = "verified"
    confidence: float = 0.85


class UnmappedSpec(BaseModel):
    source_id: str
    source_label: str
    source_url: str
    raw_name: str
    raw_value: str
    checked_at: datetime


class NormalizedCandidate(BaseModel):
    name: str
    brand: str | None = None
    model_code: str | None = None
    gtin: str | None = None
    category_hint: str | None = None
    variants: list[str] = Field(default_factory=list)
    availability: str | None = None
    image_url: str | None = None
    product_url: str | None = None
    seller: str | None = None
    discovery_source: str | None = None
    discovery_sources: list[str] = Field(default_factory=list)
    retailer_name: str | None = None
    retailer_product_url: str | None = None
    comparison_product_url: str | None = None
    original_offer_url: str | None = None
    note: str = ""
    source_ids: list[str] = Field(default_factory=list)
    source_urls: list[str] = Field(default_factory=list)
    offers: list[NormalizedOffer] = Field(default_factory=list)
    ratings: list[SourceDocument] = Field(default_factory=list)
    reviews: list[SourceDocument] = Field(default_factory=list)
    collected_reviews: list[RawReview] = Field(default_factory=list)
    review_summary: str | None = None
    overall_review_sentiment: Literal["positive", "mixed", "negative"] | None = None
    average_review_rating: float | None = None
    review_count: int | None = None
    positive_aspects: list[str] = Field(default_factory=list)
    negative_aspects: list[str] = Field(default_factory=list)
    common_complaints: list[str] = Field(default_factory=list)
    review_analysis_confidence: float | None = None
    detail_checked_hosts: list[str] = Field(default_factory=list)
    specs: list[NormalizedSpec] = Field(default_factory=list)
    unmapped: list[UnmappedSpec] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)


class SourceExecutionResult(BaseModel):
    source_key: str
    status: str  # ok | partial | blocked | robots_blocked | credentials_missing | error
    method: str | None = None
    scraping_strategy: str = "site_specific"
    stage: str = "completed"
    error_kind: str | None = None
    duration_ms: int = 0
    applied_filters: list[str] = Field(default_factory=list)
    unsupported_filters: list[str] = Field(default_factory=list)
    requests_made: int = 0
    products_discovered: int = 0
    products_extracted: int = 0
    extraction_failures: int = 0
    error: str | None = None
    notes: list[str] = Field(default_factory=list)
