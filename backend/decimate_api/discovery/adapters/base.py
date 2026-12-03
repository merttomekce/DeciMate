"""Base adapter protocol, adapter registry, and shared JSON-LD / HTML extraction helpers."""

from __future__ import annotations

import html as html_lib
import json
import re
from datetime import datetime
from typing import Any, Literal, Protocol
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup
from pydantic import BaseModel, Field

from ...config import Settings
from ...db.models import Source
from ...domain.enums import Operator, RequirementKind
from ...domain.normalization import fold, parse_number
from ...research.sources import classify_url
from ..http import FetchProblem, PoliteHttpClient, RequestBudget
from ..models import PlanStep, RawListing, RawOffer, RawSpec


class CredentialsMissing(FetchProblem):
    """Official API credentials are missing or incomplete."""

    kind = "credentials_missing"


class AdapterMeta(BaseModel):
    key: str
    name: str
    description: str
    access_method: Literal["structured_html", "official_api"]
    supports_categories: list[str] = Field(default_factory=list)
    supports_keyword_search: bool = False
    requires_credentials: bool = False
    default_config: dict[str, Any] = Field(default_factory=dict)


class SourceAdapter(Protocol):
    meta: AdapterMeta

    def allowed_hosts(self, source: Source) -> set[str]: ...

    def credentials_status(self, settings: Settings, source: Source) -> tuple[bool, str | None]: ...

    def plan_step(
        self,
        source: Source,
        category: str,
        queries: list[str],
        requirements: list[dict[str, Any]],
        detail_limit: int,
    ) -> PlanStep | None: ...

    async def discover(
        self,
        client: PoliteHttpClient,
        settings: Settings,
        source: Source,
        step: PlanStep,
        budget: RequestBudget,
    ) -> tuple[list[RawListing], list[str]]: ...

    async def test_connection(
        self,
        client: PoliteHttpClient,
        settings: Settings,
        source: Source,
        category: str = "tv",
        query: str | None = None,
    ) -> dict[str, Any]: ...


ADAPTERS: dict[str, SourceAdapter] = {}


def register_adapter(adapter: SourceAdapter) -> SourceAdapter:
    ADAPTERS[adapter.meta.key] = adapter
    return adapter


def get_adapter(name: str) -> SourceAdapter | None:
    return ADAPTERS.get(name)


def list_adapters() -> list[AdapterMeta]:
    return [a.meta for a in ADAPTERS.values()]


# --------------------------------------------------------------------------- shared parsing helpers

_JSONLD_RE = re.compile(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.I | re.S)

# Standalone feature markers often listed without "Key: Value" in Turkish/English descriptions
FEATURE_FLAG_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("vrr", re.compile(r"\bVRR\b|variable refresh rate|de[ğg]i[şs]ken yenileme", re.I)),
    ("dolby_vision", re.compile(r"\bDolby\s+Vision\b", re.I)),
    ("hdmi_2_1", re.compile(r"\bHDMI\s*2\.1\b", re.I)),
    ("wireless", re.compile(r"\bBluetooth\b|\bKablosuz\b|\bWireless\b", re.I)),
    ("noise_cancelling", re.compile(r"\bANC\b|Aktif\s+G[üu]r[üu]lt[üu]\s+Engelleme|Active\s+Noise\s+Cancell", re.I)),
]


def clean_price(val: Any) -> float | None:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        f = float(val)
        return f if f > 0 else None
    if isinstance(val, str):
        # Strip TL / TRY currency words before calling parse_number
        s = val.replace("TL", "").replace("TRY", "").replace("₺", "").strip()
        num = parse_number(s)
        return num if num and num > 0 else None
    return None


def _abs_url(base_url: str, maybe: Any) -> str | None:
    if not isinstance(maybe, str) or not maybe.strip():
        return None
    u = maybe.strip()
    if u.startswith("//"):
        scheme = urlparse(base_url).scheme or "https"
        return f"{scheme}:{u}"
    if u.startswith("/"):
        return urljoin(base_url, u)
    if u.startswith(("http://", "https://")):
        return u
    return urljoin(base_url, u)


def _image_from_field(img: Any, base_url: str) -> str | None:
    if isinstance(img, str):
        return _abs_url(base_url, img)
    if isinstance(img, list) and img:
        return _image_from_field(img[0], base_url)
    if isinstance(img, dict):
        return _abs_url(base_url, img.get("url") or img.get("contentUrl"))
    return None


def _brand_from_field(brand: Any) -> str | None:
    if isinstance(brand, str):
        return brand.strip() or None
    if isinstance(brand, dict):
        n = brand.get("name")
        return str(n).strip() if n else None
    return None


def _seller_from_field(seller: Any) -> str | None:
    if isinstance(seller, str):
        return seller.strip() or None
    if isinstance(seller, dict):
        n = seller.get("name")
        return str(n).strip() if n else None
    return None


def extract_jsonld_objects(html: str) -> list[dict[str, Any]]:
    """Extract JSON-LD dicts (flattening top-level arrays and @graph lists)."""
    out: list[dict[str, Any]] = []
    for raw in _JSONLD_RE.findall(html):
        cleaned = raw.strip()
        if not cleaned:
            continue
        # Remove raw control characters inside JSON strings that some sites emit
        cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", " ", cleaned)
        try:
            data = json.loads(cleaned)
        except ValueError:
            continue
        stack = data if isinstance(data, list) else [data]
        while stack:
            item = stack.pop(0)
            if not isinstance(item, dict):
                continue
            out.append(item)
            graph = item.get("@graph")
            if isinstance(graph, list):
                stack.extend(g for g in graph if isinstance(g, dict))
    return out


def _types_of(obj: dict[str, Any]) -> set[str]:
    t = obj.get("@type")
    if isinstance(t, str):
        return {t.casefold()}
    if isinstance(t, list):
        return {str(x).casefold() for x in t}
    return set()


def _parse_offers_field(offers: Any, base_url: str) -> list[RawOffer]:
    if not offers:
        return []
    if isinstance(offers, dict):
        nested = offers.get("offers")
        if isinstance(nested, list) and nested:
            out: list[RawOffer] = []
            for item in nested:
                out.extend(_parse_offers_field(item, base_url))
            if out:
                return out
        price = clean_price(offers.get("price") or offers.get("lowPrice"))
        if price is None:
            return []
        currency = str(offers.get("priceCurrency") or "TRY").upper()
        seller = _seller_from_field(offers.get("seller"))
        url = _abs_url(base_url, offers.get("url"))
        avail = str(offers.get("availability") or "") or None
        cond = str(offers.get("itemCondition") or "") or None
        return [RawOffer(price=price, currency=currency, seller=seller, url=url, availability=avail, condition=cond)]
    if isinstance(offers, list):
        out = []
        for item in offers:
            out.extend(_parse_offers_field(item, base_url))
        return out
    return []


def _parse_additional_properties(props: Any) -> list[RawSpec]:
    if not isinstance(props, list):
        return []
    out: list[RawSpec] = []
    for p in props:
        if not isinstance(p, dict):
            continue
        label = str(p.get("name") or "").strip()
        val = p.get("value")
        if label and val is not None and str(val).strip():
            unit = str(p.get("unitText") or p.get("unitCode") or "").strip()
            val_str = f"{str(val).strip()} {unit}".strip() if unit and unit not in str(val) else str(val).strip()
            out.append(RawSpec(label=label, value=val_str, origin="structured"))
    return out


def product_dict_to_listing(
    obj: dict[str, Any],
    *,
    source_key: str,
    source_name: str,
    page_url: str,
    retrieved_at: datetime,
    detail_level: Literal["listing", "detail"] = "listing",
    aggregator: bool = False,
) -> RawListing | None:
    name = html_lib.unescape(str(obj.get("name") or "")).strip()
    if not name:
        return None
    url = _abs_url(page_url, obj.get("url") or obj.get("@id")) or page_url
    image_url = _image_from_field(obj.get("image"), page_url)
    brand = _brand_from_field(obj.get("brand"))
    sku = str(obj.get("sku") or "").strip() or None
    model = str(obj.get("model") or obj.get("mpn") or sku or "").strip() or None
    gtin = str(obj.get("gtin13") or obj.get("gtin14") or obj.get("gtin12") or obj.get("gtin8") or obj.get("gtin") or "").strip() or None
    desc = html_lib.unescape(str(obj.get("description") or "")).strip() or None
    specs = _parse_additional_properties(obj.get("additionalProperty"))
    offers = _parse_offers_field(obj.get("offers"), page_url)
    host_type = classify_url(page_url, bool(offers))[0].value
    source_type: Literal["retailer", "manufacturer", "review", "other"]
    source_type = host_type if host_type in ("retailer", "manufacturer", "review") else "retailer"
    return RawListing(
        source_key=source_key,
        source_name=source_name,
        name=name,
        url=url,
        page_url=page_url,
        image_url=image_url,
        brand=brand,
        model=model,
        gtin=gtin,
        sku=sku,
        description=desc,
        specs=specs,
        offers=offers,
        retrieved_at=retrieved_at,
        detail_level=detail_level,
        source_type=source_type,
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
) -> list[RawListing]:
    out: list[RawListing] = []
    seen_urls: set[str] = set()
    for obj in objs:
        types = _types_of(obj)
        if "itemlist" not in types:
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
            if ptypes and "product" not in ptypes and not prod.get("name"):
                continue
            listing = product_dict_to_listing(
                prod,
                source_key=source_key,
                source_name=source_name,
                page_url=page_url,
                retrieved_at=retrieved_at,
                detail_level="listing",
                aggregator=aggregator,
            )
            if listing and listing.url not in seen_urls:
                seen_urls.add(listing.url)
                out.append(listing)
    return out


def listing_from_product_jsonld(
    objs: list[dict[str, Any]],
    *,
    source_key: str,
    source_name: str,
    page_url: str,
    retrieved_at: datetime,
    aggregator: bool = False,
) -> RawListing | None:
    for obj in objs:
        if "product" in _types_of(obj):
            listing = product_dict_to_listing(
                obj,
                source_key=source_key,
                source_name=source_name,
                page_url=page_url,
                retrieved_at=retrieved_at,
                detail_level="detail",
                aggregator=aggregator,
            )
            if listing:
                return listing
    return None


def extract_html_spec_pairs(html: str) -> list[RawSpec]:
    """Extract structured Label -> Value pairs from HTML tables and definition lists."""
    soup = BeautifulSoup(html, "html.parser")
    out: list[RawSpec] = []
    seen: set[tuple[str, str]] = set()

    def _add(k: str, v: str) -> None:
        key = re.sub(r"\s+", " ", k).strip(" :\n\t")
        val = re.sub(r"\s+", " ", v).strip()
        if 1 < len(key) <= 70 and 0 < len(val) <= 160 and (key, val) not in seen:
            seen.add((key, val))
            out.append(RawSpec(label=key, value=val, origin="structured"))

    for row in soup.select("table tr"):
        cells = row.find_all(["th", "td"], recursive=False)
        if len(cells) >= 2:
            _add(cells[0].get_text(" ", strip=True), cells[1].get_text(" ", strip=True))
    for dl in soup.find_all("dl"):
        for dt, dd in zip(dl.find_all("dt"), dl.find_all("dd")):
            _add(dt.get_text(" ", strip=True), dd.get_text(" ", strip=True))
    return out


def extract_key_value_text_specs(text: str) -> list[RawSpec]:
    """Parse 'Label: Value' lines/segments plus explicit boolean feature keywords."""
    out: list[RawSpec] = []
    seen: set[tuple[str, str]] = set()

    def _add(label: str, val: str) -> None:
        l = re.sub(r"\s+", " ", label).strip(" :-•|")
        v = re.sub(r"\s+", " ", val).strip(" :-•|")
        if 1 < len(l) <= 60 and 0 < len(v) <= 140 and (l.casefold(), v.casefold()) not in seen:
            seen.add((l.casefold(), v.casefold()))
            out.append(RawSpec(label=l, value=v, origin="description_text"))

    for raw_line in re.split(r"[\r\n•|]+", text):
        line = raw_line.strip()
        if ":" in line:
            label, _, val = line.partition(":")
            if label and val and not label.lower().startswith(("http", "https")):
                _add(label, val)

    for key, pat in FEATURE_FLAG_RULES:
        if pat.search(text):
            _add(key, "Yes")
    return out


def filter_and_rank_listings(
    listings: list[RawListing],
    requirements: list[dict[str, Any]],
    queries: list[str],
    limit: int,
) -> list[RawListing]:
    """Pre-rank listing-page candidates locally before spending polite detail requests."""
    max_price: float | None = None
    min_size: float | None = None
    wanted_brands: set[str] = set()
    for req in requirements:
        attr = req.get("attribute")
        op = req.get("operator")
        kind = req.get("kind")
        val = req.get("value")
        if attr == "price_try" and kind == RequirementKind.HARD.value and op in (Operator.LTE.value, Operator.LT.value):
            p = clean_price(val)
            if p:
                max_price = p if max_price is None else min(max_price, p)
        elif attr == "screen_size_in" and op in (Operator.GTE.value, Operator.GT.value):
            s = parse_number(str(val))
            if s:
                min_size = s
        elif attr == "brand" and op == Operator.EQ.value and isinstance(val, str):
            wanted_brands.add(fold(val))

    query_tokens = {t for q in queries for t in re.findall(r"[a-z0-9]+", fold(q)) if len(t) >= 3}

    def _score(item: RawListing) -> tuple[int, float]:
        score = 0
        # Prefer listings that actually link to a distinct detail URL
        if item.url and item.url != item.page_url:
            score += 20
        # Price check against max budget (soft head-start tolerance +15% in case another seller is cheaper)
        prices = [o.price for o in item.offers if o.price is not None]
        best_price = min(prices) if prices else None
        if max_price is not None and best_price is not None:
            if best_price <= max_price:
                score += 40
            elif best_price <= max_price * 1.15:
                score += 10
            else:
                score -= 25
        # Screen size quick match from listing specs or title
        if min_size is not None:
            for sp in item.specs:
                if "ekran" in fold(sp.label) or "screen" in fold(sp.label) or "size" in fold(sp.label):
                    sz = parse_number(sp.value)
                    if sz is not None:
                        score += 25 if sz >= min_size else -25
                        break
        if wanted_brands and item.brand and fold(item.brand) in wanted_brands:
            score += 15
        text_fold = fold(f"{item.name} {item.brand or ''} {item.description or ''}")
        hits = sum(1 for t in query_tokens if t in text_fold)
        score += min(hits, 6) * 3
        return (-score, best_price if best_price is not None else 9e9)

    ranked = sorted(listings, key=_score)
    return ranked[:limit]
