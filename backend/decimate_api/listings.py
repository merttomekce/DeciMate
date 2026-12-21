"""Account listings and explicitly shared second-hand offers."""
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import JSON, Boolean, Column, Integer, LargeBinary, MetaData, String, Table, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from .compatibility import PRICE_MAX_AGE
from .decisions import _clear_ineligible_selection, _record_evaluation, complete_research
from .research_models import AttributeEvidence, AttributeName, Candidate, Evidence, Research, ShortText, SourceDocument, now

listings = Table(
    "secondhand_listing", MetaData(),
    Column("id", String, primary_key=True),
    Column("owner", String, nullable=False, index=True),
    Column("category", String, nullable=False, index=True),
    Column("price", Integer, nullable=False),
    Column("published", String, nullable=False),
    Column("shared", Boolean, nullable=False, server_default="0"),
    Column("withdrawn", Boolean, nullable=False, server_default="0"),
    Column("details", JSON, nullable=False),
    Column("photo", LargeBinary, nullable=False),
)
listing_library = Table(
    "secondhand_library", listings.metadata,
    Column("viewer", String, primary_key=True),
    Column("listing_id", String, primary_key=True),
    Column("viewed", String),
    Column("saved", String),
)
fields = (listings.c.id, listings.c.owner, listings.c.published, listings.c.details, listings.c.shared)
ListingCategory = Literal["television", "laptop", "monitor", "headphones", "smartphone"]


def visible_to(viewer: str):
    access = listings.c.shared.is_(True)
    if viewer:
        access = access | (listings.c.owner == viewer)
    return listings.c.withdrawn.is_(False) & access


def private_listing_ids(owner: str):
    return select(listings.c.id).where(listings.c.shared.is_(False), listings.c.owner != owner)


class Feature(BaseModel):
    name: AttributeName
    value: ShortText


class Draft(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    title: str = Field(default="", max_length=120)
    category: ListingCategory | None = None
    brand: str = Field(default="", max_length=60)
    model_code: str = Field(default="", max_length=80)
    description: str = Field(default="", max_length=800)
    attributes: list[Feature] = Field(default_factory=list, max_length=12)


class Offer(Draft):
    title: str = Field(min_length=1, max_length=120)
    category: ListingCategory
    condition: Literal["Like new", "Good", "Fair", "Needs repair"]
    price: int = Field(gt=0, le=100_000_000, strict=True)


def _candidate(identifier: str, offer: Offer) -> Candidate:
    source = "secondhand-" + identifier
    url = "/secondhand?listing=" + identifier
    at = now()
    facts = [Feature(name="Condition", value=offer.condition), *offer.attributes]
    return Candidate(
        id=source, listing_id=identifier, name=offer.title,
        note=offer.condition + (". " + offer.description if offer.description else ""),
        model_code=offer.model_code or None, brand=offer.brand or None,
        seller="DeciMate second-hand", product_url=url, source_urls=[url],
        image_url=f"/api/listings/{identifier}/photo",
        evidence=[Evidence(
            id=source + "-price", field="price_try", value=offer.price, verification="verified",
            mode="live", source_id=source, source_label="DeciMate asking price", source_url=url,
            checked_at=at, quote=f"{offer.price} TL",
        )],
        attributes=[AttributeEvidence(
            id=f"{source}-spec-{i}", name=fact.name, value=fact.value, verification="unverified",
            source_id=source, source_label="Seller statement", source_url=url, checked_at=at,
        ) for i, fact in enumerate(facts)],
    )


def matching_offers(engine: Engine, research: Research, owner: str, question: str = "") -> list[Candidate]:
    brief = research.brief
    if not research.confirmed or research.test or brief.category == "other":
        return []
    query = select(listings.c.id, listings.c.details).where(
        listings.c.category == brief.category, listings.c.owner != owner, visible_to(""),
    )
    if brief.budget_try:
        query = query.where(listings.c.price <= brief.budget_try)
    if brief.min_budget_try:
        query = query.where(listings.c.price >= brief.min_budget_try)
    with engine.connect() as conn:
        rows = conn.execute(query.order_by(listings.c.published.desc()).limit(200)).all()

    def terms(text: str) -> set[str]:
        return set(re.findall(r"\w{2,}", text.casefold()))

    wanted = terms(" ".join([research.request, question, *brief.preferences, *(r.value for r in brief.requirements)]))

    def order(row):
        item = row.details
        words = terms(" ".join([item["title"], item["brand"], item["model_code"],
                                *(a["value"] for a in item["attributes"])]))
        return -len(words & wanted), item["price"]

    known = {c.listing_id for c in research.candidates}
    return [_candidate(row.id, Offer.model_validate(row.details))
            for row in sorted(rows, key=order)[:6] if row.id not in known]


def listing_passages(research: Research, origin: str) -> list[tuple[str, SourceDocument]]:
    """Citable asking prices and seller statements for visible second-hand candidates."""
    out = []
    for candidate in research.candidates:
        if not candidate.listing_id or candidate.withdrawn:
            continue
        model_scope = candidate.model_code or candidate.id
        url = f"{origin.rstrip('/')}/secondhand?listing={candidate.listing_id}"
        price = next((item for item in candidate.evidence if item.field == "price_try"), None)
        if price and price.value:
            out.append((candidate.id, SourceDocument(source_url=url, model_code=model_scope,
                kind="offer", mode="live", checked_at=price.checked_at,
                text=f"{candidate.name}: {price.value:g} TL. Seller reported condition: {candidate.note[:400]}")))
        facts = candidate.attributes[:12]
        if facts:
            out.append((candidate.id, SourceDocument(source_url=url,
                model_code=model_scope, kind="specification", mode="live",
                checked_at=now(),
                text="\n".join(f"Seller statement for {candidate.name}: {fact.name}: {fact.value}"
                               for fact in facts))))
    return out


def refresh_offers(engine: Engine, research: Research, owner: str, question: str = "") -> None:
    local = matching_offers(engine, research, owner, question)
    if local:
        # A catalog refresh must not mark the web search as complete.
        previous = research.researched, research.refresh_pending
        complete_research(research, local, source_label="DeciMate second-hand listings")
        research.researched, research.refresh_pending = previous


def refresh_availability(session: Session, research: Research) -> None:
    saved = {c.listing_id: c for c in research.candidates if c.listing_id and not c.withdrawn}
    if not saved:
        return
    active = set(session.scalars(select(listings.c.id).where(listings.c.id.in_(saved), listings.c.withdrawn.is_(False))))
    at = now()
    for identifier, candidate in saved.items():
        if identifier not in active:
            candidate.withdrawn = True
            candidate.image_url = None
            candidate.product_url = None
            _record_evaluation(research, candidate)
        else:
            # An offer is immutable. Its presence confirms the asking price again.
            for item in candidate.evidence:
                if item.source_id == candidate.id and item.field == "price_try" and at - item.checked_at > PRICE_MAX_AGE:
                    item.checked_at = at
                    _record_evaluation(research, candidate)
    _clear_ineligible_selection(research)
