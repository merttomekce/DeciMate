"""Base adapter protocol, adapter registry, and shared schema.org JSON-LD / HTML helpers."""

from __future__ import annotations

import html as html_lib
import re
from datetime import datetime
from typing import Any, Literal, Protocol
from urllib.parse import urljoin, urlparse

from pydantic import BaseModel, Field

from ...research_models import Brief
from ..html_parse import extract_spec_pairs_from_html, parse_price_try
from ..http import RequestBudget, ScrapingHttpClient
from ..models import RawOffer, RawProductListing, RawReview, RawSpec, SourcePlanStep


class AdapterMetadata(BaseModel):
    key: str
    name: str
    description: str
    access_method: Literal["structured_html", "official_api"]
    supports_categories: list[str] = Field(default_factory=list)
    supports_keyword_search: bool = False
    requires_credentials: bool = False
    default_config: dict[str, Any] = Field(default_factory=dict)


class SourceConfigRecord(BaseModel):
    id: str
    key: str
    name: str
    base_url: str
    adapter: str
    enabled: bool = True
    categories: list[str] = Field(default_factory=list)
    access_method: str = "structured_html"
    config: dict[str, Any] = Field(default_factory=dict)
    notes: str = ""
    is_default: bool = False
    availability: str = "untested"  # untested | operational | restricted | temporarily_unavailable | robots_blocked | credentials_required | error
    availability_detail: str | None = None
    blocked_until: datetime | None = None
    last_success_at: datetime | None = None
    last_attempt_at: datetime | None = None
    last_error: str | None = None
    consecutive_failures: int = 0
    last_test_at: datetime | None = None
    last_test_ok: bool | None = None
    last_test_report: dict[str, Any] = Field(default_factory=dict)


class SourceAdapter(Protocol):
    meta: AdapterMetadata

    def allowed_hosts(self, source: SourceConfigRecord) -> set[str]: ...

    def credentials_status(self, source: SourceConfigRecord) -> tuple[bool, str | None]: ...

    def plan_step(
        self,
        source: SourceConfigRecord,
        brief: Brief,
        queries: list[str],
        detail_limit: int,
    ) -> SourcePlanStep | None: ...

    async def discover(
        self,
        client: ScrapingHttpClient,
        source: SourceConfigRecord,
        step: SourcePlanStep,
        budget: RequestBudget,
    ) -> tuple[list[RawProductListing], list[str]]: ...

    async def enrich_url(
        self,
        client: ScrapingHttpClient,
        source: SourceConfigRecord,
        product_url: str,
        budget: RequestBudget,
    ) -> RawProductListing | None: ...

    async def test_connection(
        self,
        client: ScrapingHttpClient,
        source: SourceConfigRecord,
        category: str = "television",
        query: str | None = None,
    ) -> dict[str, Any]: ...


ADAPTER_REGISTRY: dict[str, SourceAdapter] = {}


def register_adapter(adapter: SourceAdapter) -> SourceAdapter:
    ADAPTER_REGISTRY[adapter.meta.key] = adapter
    return adapter


def get_adapter(key: str) -> SourceAdapter | None:
    return ADAPTER_REGISTRY.get(key)


def list_adapters() -> list[AdapterMetadata]:
    return [adapter.meta for adapter in ADAPTER_REGISTRY.values()]


# --------------------------------------------------------------------------- shared helpers

FEATURE_KEYWORD_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("vrr", re.compile(r"\bVRR\b|variable refresh rate|de[ğg]i[şs]ken yenileme", re.I)),
    ("hdmi_2_1", re.compile(r"\bHDMI\s*2\.1\b", re.I)),
    ("hdr", re.compile(r"\bDolby\s+Vision\b|\bHDR10\+?\b", re.I)),
    ("noise_cancellation", re.compile(r"\bANC\b|Aktif\s+G[üu]r[üu]lt[üu]\s+Engelleme|Active\s+Noise\s+Cancell", re.I)),
    ("connectivity", re.compile(r"\bBluetooth(?:\s*\d\.\d)?\b|\bWi-Fi\b", re.I)),
]


def _abs_url(base: str, val: Any) -> str | None:
    if not isinstance(val, str) or not val.strip():
        return None
    u = val.strip()
    if u.startswith("//"):
        return f"{urlparse(base).scheme or 'https'}:{u}"
    return urljoin(base, u)


def _image_of(img: Any, base: str) -> str | None:
    if isinstance(img, str):
        return _abs_url(base, img)
    if isinstance(img, list) and img:
        return _image_of(img[0], base)
    if isinstance(img, dict):
        return _abs_url(base, img.get("url") or img.get("contentUrl"))
    return None


def _name_of(val: Any) -> str | None:
    if isinstance(val, str):
        return val.strip() or None
    if isinstance(val, dict) and val.get("name"):
        return str(val["name"]).strip() or None
    return None


def _types_of(obj: dict[str, Any]) -> set[str]:
    t = obj.get("@type")
    if isinstance(t, str):
        return {t.casefold()}
    if isinstance(t, list):
        return {str(x).casefold() for x in t}
    return set()


def _parse_offers(offers: Any, base: str) -> list[RawOffer]:
    if not offers:
        return []
    if isinstance(offers, dict):
        nested = offers.get("offers")
        if isinstance(nested, list) and nested:
            out: list[RawOffer] = []
            for entry in nested:
                out.extend(_parse_offers(entry, base))
            if out:
                return out
        price = parse_price_try(offers.get("price") or offers.get("lowPrice"))
        if price is None:
            return []
        currency = str(offers.get("priceCurrency") or "TRY").upper()
        seller = _name_of(offers.get("seller"))
        url = _abs_url(base, offers.get("url"))
        avail = str(offers.get("availability") or "") or None
        return [RawOffer(price=price, currency=currency, seller=seller, url=url, original_url=url, availability=avail)]
    if isinstance(offers, list):
        out = []
        for entry in offers:
            out.extend(_parse_offers(entry, base))
        return out
    return []


def _parse_additional_properties(props: Any) -> list[RawSpec]:
    if not isinstance(props, list):
        return []
    out: list[RawSpec] = []
    for p in props:
        if not isinstance(p, dict):
            continue
        lbl = str(p.get("name") or "").strip()
        val = p.get("value")
        if lbl and val is not None and str(val).strip():
            unit = str(p.get("unitText") or p.get("unitCode") or "").strip()
            vstr = f"{str(val).strip()} {unit}".strip() if unit and unit not in str(val) else str(val).strip()
            out.append(RawSpec(label=lbl, value=vstr, origin="structured"))
    return out


def _parse_rating_value(value: Any, best_rating: Any = 5) -> float | None:
    if value is None:
        return None
    try:
        raw = float(str(value).strip().replace(",", "."))
    except ValueError:
        return None
    if raw <= 0:
        return None
    try:
        best = float(str(best_rating).strip().replace(",", ".")) if best_rating is not None else 5.0
    except ValueError:
        best = 5.0
    if best > 5.0:
        raw = (raw / best) * 5.0
    if 0 < raw <= 5.0:
        return round(raw, 2)
    return None


def _parse_review_count(value: Any) -> int | None:
    if value is None:
        return None
    digits = re.sub(r"\D", "", str(value))
    if not digits:
        return None
    count = int(digits)
    return count if count >= 0 else None


def _variant_tokens_conflict(product_name: str, reviewed_name: str) -> bool:
    """Reject a review when itemReviewed.name specifies a conflicting capacity/size/screen variant."""
    if not product_name or not reviewed_name:
        return False
    p_low, r_low = product_name.casefold(), reviewed_name.casefold()
    for pat in (
        r"\b(\d{2,4}\s*(?:gb|tb))\b",
        r"\b(\d{2}\s*(?:inç|inc|inch|\"|″))\b",
        r"\b(\d{1,4}\s*(?:ml|gr|g))\b",
    ):
        p_vals = {re.sub(r"\s+", "", m) for m in re.findall(pat, p_low)}
        r_vals = {re.sub(r"\s+", "", m) for m in re.findall(pat, r_low)}
        if p_vals and r_vals and p_vals != r_vals:
            return True
    return False


def listing_from_product_dict(
    obj: dict[str, Any],
    *,
    source_key: str,
    source_name: str,
    page_url: str,
    retrieved_at: datetime,
    detail_level: Literal["listing", "detail"] = "listing",
    aggregator: bool = False,
) -> RawProductListing | None:
    name = html_lib.unescape(str(obj.get("name") or "")).strip()
    if not name:
        return None
    url = _abs_url(page_url, obj.get("url") or obj.get("@id")) or page_url
    image_url = _image_of(obj.get("image"), page_url)
    brand = _name_of(obj.get("brand"))
    sku = str(obj.get("sku") or "").strip() or None
    model = str(obj.get("model") or obj.get("mpn") or sku or "").strip() or None
    gtin = str(obj.get("gtin13") or obj.get("gtin14") or obj.get("gtin12") or obj.get("gtin8") or obj.get("gtin") or "").strip() or None
    desc = html_lib.unescape(str(obj.get("description") or "")).strip() or None
    agg_raw = obj.get("aggregateRating")
    if isinstance(agg_raw, list) and agg_raw:
        agg_raw = agg_raw[0]
    average_rating: float | None = None
    review_count: int | None = None
    if isinstance(agg_raw, dict):
        average_rating = _parse_rating_value(agg_raw.get("ratingValue"), agg_raw.get("bestRating", 5))
        review_count = _parse_review_count(agg_raw.get("reviewCount"))
        if review_count is None:
            review_count = _parse_review_count(agg_raw.get("ratingCount"))
    reviews: list[RawReview] = []
    seen_review_texts: set[str] = set()
    raw_reviews = obj.get("review")
    if isinstance(raw_reviews, dict):
        raw_reviews = [raw_reviews]
    if isinstance(raw_reviews, list):
        for index, review in enumerate(raw_reviews, 1):
            if not isinstance(review, dict):
                continue
            if reviewed := review.get("itemReviewed"):
                if not isinstance(reviewed, dict):
                    continue
                reviewed_model = reviewed.get("model") or reviewed.get("mpn") or reviewed.get("sku")
                if reviewed_model:
                    if not model or str(reviewed_model).strip().casefold() != model.casefold():
                        continue
                elif not obj.get("@id") or reviewed.get("@id") != obj["@id"]:
                    continue
                reviewed_name = str(reviewed.get("name") or "").strip()
                if reviewed_name and _variant_tokens_conflict(name, reviewed_name):
                    continue
            body = review.get("reviewBody")
            if not isinstance(body, str):
                continue
            clean_body = html_lib.unescape(body).strip()
            if not clean_body:
                continue
            norm_body = " ".join(clean_body.split()).casefold()
            if norm_body in seen_review_texts:
                continue
            seen_review_texts.add(norm_body)
            review_url = _abs_url(url, review.get("url") or review.get("@id")) or f"{url}#review-{index}"
            if urlparse(review_url).hostname != urlparse(url).hostname:
                review_url = f"{url}#review-{index}"
            r_rating_obj = review.get("reviewRating")
            r_rating: float | None = None
            if isinstance(r_rating_obj, dict):
                r_rating = _parse_rating_value(r_rating_obj.get("ratingValue"), r_rating_obj.get("bestRating", 5))
            r_author = _name_of(review.get("author"))
            r_date = str(review.get("datePublished") or "").strip() or None
            r_title = html_lib.unescape(str(review.get("name") or review.get("headline") or "")).strip() or None
            reviews.append(
                RawReview(
                    url=review_url,
                    model_code=model or sku or "",
                    text=clean_body,
                    rating=r_rating,
                    author=r_author,
                    date=r_date,
                    title=r_title,
                )
            )
    if average_rating is None and reviews:
        rated = [r.rating for r in reviews if r.rating is not None]
        if rated:
            average_rating = round(sum(rated) / len(rated), 2)
    return RawProductListing(
        source_key=source_key,
        source_name=source_name,
        name=name,
        url=url,
        page_url=page_url,
        image_url=image_url,
        brand=brand,
        model_code=model,
        gtin=gtin,
        description=desc,
        specs=_parse_additional_properties(obj.get("additionalProperty")),
        offers=_parse_offers(obj.get("offers"), page_url),
        reviews=reviews,
        average_rating=average_rating,
        review_count=review_count if review_count is not None else (len(reviews) if reviews else None),
        retrieved_at=retrieved_at,
        detail_level=detail_level,
        aggregator=aggregator,
    )


def listings_from_itemlist(
    objs: list[dict[str, Any]],
    *,
    source_key: str,
    source_name: str,
    page_url: str,
    retrieved_at: datetime,
    aggregator: bool = False,
) -> list[RawProductListing]:
    out: list[RawProductListing] = []
    seen: set[str] = set()
    for obj in objs:
        if "itemlist" not in _types_of(obj):
            continue
        elems = obj.get("itemListElement")
        if not isinstance(elems, list):
            continue
        for elem in elems:
            if not isinstance(elem, dict):
                continue
            prod = elem.get("item") if isinstance(elem.get("item"), dict) else elem
            if not isinstance(prod, dict):
                continue
            ptypes = _types_of(prod)
            # Storefronts also publish menus as ItemLists of named links.
            if not ({"product", "productgroup"} & ptypes) and not any(prod.get(k) for k in (
                "offers", "sku", "mpn", "model", "gtin", "gtin8", "gtin12", "gtin13", "gtin14", "additionalProperty",
            )):
                continue
            item = listing_from_product_dict(
                prod,
                source_key=source_key,
                source_name=source_name,
                page_url=page_url,
                retrieved_at=retrieved_at,
                detail_level="listing",
                aggregator=aggregator,
            )
            if item and item.url not in seen:
                seen.add(item.url)
                out.append(item)
    return out


def listing_from_product_jsonld(
    objs: list[dict[str, Any]],
    *,
    source_key: str,
    source_name: str,
    page_url: str,
    retrieved_at: datetime,
    aggregator: bool = False,
) -> RawProductListing | None:
    for obj in objs:
        if {"product", "productgroup"} & _types_of(obj):
            item = listing_from_product_dict(
                obj,
                source_key=source_key,
                source_name=source_name,
                page_url=page_url,
                retrieved_at=retrieved_at,
                detail_level="detail",
                aggregator=aggregator,
            )
            if item:
                return item
    return None


def extract_key_value_text_specs(text: str) -> list[RawSpec]:
    out: list[RawSpec] = []
    seen: set[tuple[str, str]] = set()

    def _add(lbl: str, val: str) -> None:
        l = re.sub(r"\s+", " ", lbl).strip(" :-•|")
        v = re.sub(r"\s+", " ", val).strip(" :-•|")
        if 1 < len(l) <= 60 and 0 < len(v) <= 140 and (l.casefold(), v.casefold()) not in seen:
            seen.add((l.casefold(), v.casefold()))
            out.append(RawSpec(label=l, value=v, origin="description_text"))

    for seg in re.split(r"[\r\n•|]+", text):
        if ":" in seg:
            k, _, v = seg.strip().partition(":")
            if k and v and not k.lower().startswith(("http", "https")):
                _add(k, v)
    for key, pat in FEATURE_KEYWORD_RULES:
        if pat.search(text):
            _add(key, "Yes")
    return out


def extract_html_table_specs(raw_html: str) -> list[RawSpec]:
    return [RawSpec(label=k, value=v, origin="structured") for k, v in extract_spec_pairs_from_html(raw_html)]


def rank_listings_for_brief(
    listings: list[RawProductListing],
    budget_max: float | None,
    min_screen: float | None,
    queries: list[str],
    limit: int,
) -> list[RawProductListing]:
    query_tokens = {t for q in queries for t in re.findall(r"[a-z0-9]+", q.casefold()) if len(t) >= 3}

    def _score(item: RawProductListing) -> tuple[int, float]:
        score = 0
        if item.url and (item.url != item.page_url or item.detail_level == "detail"):
            score += 20
        prices = [o.price for o in item.offers if o.price is not None]
        best_p = min(prices) if prices else None
        if budget_max is not None and best_p is not None:
            if best_p <= budget_max:
                score += 40
            elif best_p <= budget_max * 1.15:
                score += 10
            else:
                score -= 25
        if min_screen is not None:
            for sp in item.specs:
                if "ekran" in sp.label.casefold() or "screen" in sp.label.casefold():
                    m = re.search(r"(\d+(?:[.,]\d+)?)", sp.value)
                    if m:
                        sz = float(m.group(1).replace(",", "."))
                        score += 25 if sz >= min_screen else -25
                        break
        haystack = f"{item.name} {item.brand or ''} {item.description or ''}".casefold()
        score += min(sum(1 for t in query_tokens if t in haystack), 6) * 3
        return (-score, best_p if best_p is not None else 9e9)

    return sorted(listings, key=_score)[: max(1, limit)]
