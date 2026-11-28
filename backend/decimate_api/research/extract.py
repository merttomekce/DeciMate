"""Evidence extraction from fetched pages.

Two extractors feed the same Pydantic-validated structure:

* deterministic: schema.org JSON-LD and ``Label: value`` / table spec rows. Works without an LLM.
* LLM: for free-form pages (articles, reviews, odd retailer layouts).

Nothing an LLM returns is trusted blindly: every claim must carry a passage that literally
occurs in the fetched page, and a price must appear in its own passage. Claims that fail
are discarded and counted.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

from ..domain.enums import EvidenceKind
from ..domain.identity import same_product
from ..domain.normalization import NUM_RE, normalize_spec, normalize_value, parse_number, resolve_key
from ..llm.base import LLMClient, LLMError, LLMUnavailable
from .types import FetchedPage

log = logging.getLogger(__name__)


class ExtractedSpec(BaseModel):
    label: str
    value: Any
    unit: str | None = None
    passage: str | None = None


class ExtractedOffer(BaseModel):
    price: Any
    currency: str | None = "TRY"
    seller: str | None = None
    availability: str | None = None
    passage: str | None = None


class ExtractedReviewPoint(BaseModel):
    polarity: Literal["pro", "con"]
    text: str
    type: Literal["subjective", "technical_fact"] = "subjective"
    passage: str | None = None


class ExtractedProduct(BaseModel):
    name: str
    brand: str | None = None
    model: str | None = None
    url: str | None = None
    specs: list[ExtractedSpec] = Field(default_factory=list)
    offers: list[ExtractedOffer] = Field(default_factory=list)
    review_points: list[ExtractedReviewPoint] = Field(default_factory=list)


class PageExtraction(BaseModel):
    page_type: Literal["product", "review", "listing", "other"] = "other"
    products: list[ExtractedProduct] = Field(default_factory=list)


@dataclass
class ClaimInput:
    kind: EvidenceKind
    key: str
    value: Any
    unit: str | None = None
    passage: str | None = None
    source_name: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class ExtractionResult:
    page_type: str
    products: list[ExtractedProduct]
    rejected: int = 0
    mode: str = "deterministic"
    warnings: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------- verification


def _norm(s: str) -> str:
    return re.sub(r"[\s|*_`>#\\]+", " ", s).casefold().strip()


def passage_in_page(passage: str | None, page: FetchedPage) -> bool:
    if not passage or len(passage.strip()) < 3:
        return False
    p = _norm(passage)
    return p in _norm(page.text) or p in _norm(page.html)


def numbers_in(text: str) -> list[float]:
    return [n for m in NUM_RE.finditer(text) if (n := parse_number(m.group(0))) is not None]


def price_matches_passage(price: float, passage: str) -> bool:
    return any(abs(n - price) < 0.011 or abs(n * 1000 - price) < 0.011 for n in numbers_in(passage))


# --------------------------------------------------------------------------- deterministic


_LD = re.compile(r"<script[^>]+type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>", re.S | re.I)


def _ld_nodes(obj: Any):  # noqa: ANN202
    if isinstance(obj, list):
        for x in obj:
            yield from _ld_nodes(x)
    elif isinstance(obj, dict):
        yield obj
        for v in obj.values():
            if isinstance(v, (list, dict)):
                yield from _ld_nodes(v)


def _is_type(node: dict, t: str) -> bool:
    ty = node.get("@type")
    return ty == t or (isinstance(ty, list) and t in ty)


def parse_jsonld(html: str) -> list[ExtractedProduct]:
    out: list[ExtractedProduct] = []
    for m in _LD.finditer(html or ""):
        try:
            data = json.loads(m.group(1).strip())
        except json.JSONDecodeError:
            continue
        for node in _ld_nodes(data):
            if not _is_type(node, "Product") or not node.get("name"):
                continue
            brand = node.get("brand")
            brand = brand.get("name") if isinstance(brand, dict) else brand
            prod = ExtractedProduct(name=str(node["name"]), brand=str(brand) if brand else None, model=str(node.get("model") or node.get("mpn") or node.get("sku") or "") or None, url=node.get("url"))
            offers = node.get("offers")
            for off in offers if isinstance(offers, list) else [offers] if isinstance(offers, dict) else []:
                price = off.get("price") if off.get("price") is not None else off.get("lowPrice")
                if price is None:
                    continue
                seller = off.get("seller")
                seller = seller.get("name") if isinstance(seller, dict) else seller
                snippet = json.dumps({k: off[k] for k in ("price", "lowPrice", "priceCurrency", "availability") if k in off}, ensure_ascii=False)
                prod.offers.append(ExtractedOffer(price=price, currency=off.get("priceCurrency"), seller=seller, availability=str(off.get("availability", "")).rsplit("/", 1)[-1] or None, passage=snippet))
            for prop in node.get("additionalProperty") or []:
                if isinstance(prop, dict) and prop.get("name") and prop.get("value") is not None:
                    prod.specs.append(ExtractedSpec(label=str(prop["name"]), value=prop["value"], unit=prop.get("unitText"), passage=json.dumps(prop, ensure_ascii=False)))
            out.append(prod)
    return out


_ROW = re.compile(r"^\s*\|?\s*(?P<l>[^|:\n]{2,60}?)\s*(?:\||:)\s*(?P<v>[^|\n]{1,120}?)\s*\|?\s*$", re.M)


def parse_spec_rows(text: str) -> list[ExtractedSpec]:
    """``Label | value`` table rows and ``Label: value`` lines whose label is a known attribute."""
    out: dict[str, ExtractedSpec] = {}
    for m in _ROW.finditer(text or ""):
        label = re.sub(r"[*_`]", "", m.group("l")).strip()
        key = resolve_key(label)
        if key is None or key in out or key == "price_try":  # prices are only trusted from structured offers
            continue
        out[key] = ExtractedSpec(label=label, value=re.sub(r"[*_`]", "", m.group("v")).strip(), passage=m.group(0).strip())
    return list(out.values())


def _title_name(page: FetchedPage) -> str:
    t = page.title or ""
    if not t:
        m = re.search(r"<h1[^>]*>(.*?)</h1>", page.html or "", re.S | re.I)
        t = re.sub(r"<[^>]+>", "", m.group(1)).strip() if m else ""
    parts = [p.strip() for p in re.split(r"\s+[|\-–—]\s+", t) if p.strip()]
    return max(parts[:2], key=len) if parts else ""


def deterministic_extract(page: FetchedPage) -> ExtractionResult:
    products = parse_jsonld(page.html)
    rows = parse_spec_rows(page.text)
    if not products and rows:
        name = _title_name(page)
        if name:
            products = [ExtractedProduct(name=name, url=page.final_url)]
    if len(products) == 1 and rows:
        have = {resolve_key(s.label) for s in products[0].specs}
        products[0].specs += [s for s in rows if resolve_key(s.label) not in have]
    for p in products:
        p.url = p.url or page.final_url
    return ExtractionResult("product" if products else "other", products, mode="deterministic")


# --------------------------------------------------------------------------- LLM


SYSTEM = """You extract product data from one web page, for the product category "{category}".
Extract ONLY what the page literally states. Never infer, calculate, or use outside knowledge.
- products: each distinct product of this category that the page gives information about
  (a retailer page has one; a review or list article may have several). name must be as written on the page.
- specs: label (as written), value (as written), unit, passage.
- offers: price (number as displayed, no currency symbol), currency (TRY for TL/₺), seller, availability, passage.
- review_points: pro or con, the text, type = "technical_fact" if it states a measurable fact,
  "subjective" if it is an opinion or feeling, passage.
- passage: an EXACT quote copied from the page text (max 300 characters) that contains the claim. Claims without an exact quote are discarded.
- page_type: product | review | listing | other.
Ignore ads, unrelated products and navigation text."""


def _claim_ok(passage: str | None, page: FetchedPage) -> bool:
    return passage_in_page(passage, page)


async def llm_extract(page: FetchedPage, llm: LLMClient, category: str | None, text_limit: int) -> ExtractionResult:
    body = (page.text or "")[:text_limit]
    user = f"URL: {page.final_url}\nTitle: {page.title}\n\nPage text:\n{body}"
    try:
        raw = await llm.complete_json(SYSTEM.format(category=category or "any"), user, PageExtraction)
    except (LLMError, LLMUnavailable, ValidationError) as exc:
        return ExtractionResult("other", [], warnings=[f"LLM extraction failed for {page.final_url}: {exc}"], mode="llm")
    rejected = 0
    kept: list[ExtractedProduct] = []
    for p in raw.products:
        specs, offers, points = [], [], []
        for s in p.specs:
            if _claim_ok(s.passage, page):
                specs.append(s)
            else:
                rejected += 1
        for o in p.offers:
            val = normalize_value("price_try", o.price)
            if val is not None and _claim_ok(o.passage, page) and price_matches_passage(val, o.passage or ""):
                offers.append(o)
            else:
                rejected += 1
        for rp in p.review_points:
            if _claim_ok(rp.passage, page):
                points.append(rp)
            else:
                rejected += 1
        kept.append(p.model_copy(update={"specs": specs, "offers": offers, "review_points": points, "url": p.url or page.final_url}))
    return ExtractionResult(raw.page_type, kept, rejected, mode="llm")


def _merge(a: list[ExtractedProduct], b: list[ExtractedProduct]) -> list[ExtractedProduct]:
    out = list(a)
    for p in b:
        match = next((q for q in out if same_product(q.name, q.model, p.name, p.model)), None)
        if match is None:
            out.append(p)
            continue
        have = {resolve_key(s.label) or s.label for s in match.specs}
        match.specs += [s for s in p.specs if (resolve_key(s.label) or s.label) not in have]
        match.offers += [o for o in p.offers if all(o.passage != x.passage for x in match.offers)]
        match.review_points += p.review_points
        match.brand = match.brand or p.brand
        match.model = match.model or p.model
    return out


async def extract_page(page: FetchedPage, llm: LLMClient | None, category: str | None, text_limit: int = 30000) -> ExtractionResult:
    det = deterministic_extract(page)
    if llm is None:
        return det
    ll = await llm_extract(page, llm, category, text_limit)
    return ExtractionResult(ll.page_type if ll.products else det.page_type, _merge(det.products, ll.products), ll.rejected, "llm+deterministic", ll.warnings)


# --------------------------------------------------------------------------- claims


def to_claims(product: ExtractedProduct) -> tuple[list[ClaimInput], int]:
    """Normalize an extracted product into evidence claims. Returns (claims, dropped_count)."""
    claims: list[ClaimInput] = []
    dropped = 0
    for s in product.specs:
        n = normalize_spec(s.label, s.value, s.unit)
        if n is None:
            dropped += 1
            continue
        claims.append(ClaimInput(EvidenceKind.SPEC, n.key, n.value, n.unit, s.passage, meta={"label": s.label, "known_attribute": n.known}))
    for o in product.offers:
        if (o.currency or "TRY").upper() not in {"TRY", "TL", "₺"}:
            dropped += 1  # no currency conversion: a foreign price is not a Turkish offer
            continue
        v = normalize_value("price_try", o.price)
        if v is None:
            dropped += 1
            continue
        claims.append(ClaimInput(EvidenceKind.OFFER, "price_try", v, "TRY", o.passage, source_name=o.seller, meta={"seller": o.seller, "availability": o.availability}))
    for rp in product.review_points:
        claims.append(ClaimInput(EvidenceKind.REVIEW_POINT, f"review_{rp.polarity}", rp.text, None, rp.passage, meta={"polarity": rp.polarity, "statement_type": rp.type}))
    return claims, dropped
