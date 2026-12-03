"""Official Amazon Creators API adapter for Amazon Türkiye (www.amazon.com.tr).

Compliance notes:
* amazon.com.tr/robots.txt disallows automated HTML scraping; PA-API 5.0 was deprecated.
* This adapter strictly uses the official Amazon Creators API (OAuth 2.0 client_credentials +
  catalog/v1/searchItems) with x-marketplace: www.amazon.com.tr.
* When API credentials are not configured via environment variables, it reports
  'credentials_missing' cleanly without scraping Amazon HTML.
"""

from __future__ import annotations

import time
from typing import Any
from urllib.parse import urlparse

from ...config import Settings
from ...db.models import Source
from ...domain.enums import Operator, RequirementKind
from ..http import PoliteHttpClient, RequestBudget
from ..models import PlanStep, RawListing, RawOffer, RawSpec
from .base import AdapterMeta, CredentialsMissing, clean_price, extract_key_value_text_specs

_SEARCH_RESOURCES = [
    "itemInfo.title",
    "itemInfo.byLineInfo",
    "itemInfo.features",
    "itemInfo.manufactureInfo",
    "itemInfo.technicalInfo",
    "itemInfo.productInfo",
    "images.primary.large",
    "offersV2.listings.price",
    "offersV2.listings.merchantInfo",
    "offersV2.listings.availability",
]


def _display_val(obj: Any) -> str | None:
    if isinstance(obj, dict):
        v = obj.get("displayValue")
        if v is None:
            return None
        unit = obj.get("unit")
        return f"{v} {unit}".strip() if unit and str(unit) not in str(v) else str(v)
    if obj is not None:
        return str(obj)
    return None


def _parse_creators_item(item: dict[str, Any], *, source_key: str, source_name: str, api_url: str, retrieved_at: Any) -> RawListing | None:
    info = item.get("itemInfo") or {}
    title = _display_val(info.get("title"))
    detail_url = item.get("detailPageURL")
    if not title or not isinstance(detail_url, str) or not detail_url.startswith("http"):
        return None
    byline = info.get("byLineInfo") or {}
    brand = _display_val(byline.get("brand")) or _display_val(byline.get("manufacturer"))
    mfg = info.get("manufactureInfo") or {}
    model = _display_val(mfg.get("model")) or _display_val(mfg.get("itemPartNumber")) or item.get("asin")

    images = item.get("images") or {}
    primary = images.get("primary") or {}
    img_url = ((primary.get("large") or primary.get("medium") or {}) if isinstance(primary, dict) else {}).get("url")

    specs: list[RawSpec] = []
    tech = info.get("technicalInfo") or {}
    if isinstance(tech, dict):
        for k, v in tech.items():
            dv = _display_val(v)
            if dv:
                specs.append(RawSpec(label=str(k), value=dv, origin="api"))
    prod_info = info.get("productInfo") or {}
    if isinstance(prod_info, dict):
        if prod_info.get("color"):
            dv = _display_val(prod_info["color"])
            if dv:
                specs.append(RawSpec(label="Color", value=dv, origin="api"))
        if prod_info.get("size"):
            dv = _display_val(prod_info["size"])
            if dv:
                specs.append(RawSpec(label="Size", value=dv, origin="api"))

    features_block = info.get("features") or {}
    feature_lines = features_block.get("displayValues") if isinstance(features_block, dict) else []
    desc = "\n".join(str(x) for x in feature_lines) if isinstance(feature_lines, list) else None
    if desc:
        specs.extend(extract_key_value_text_specs(desc))

    offers: list[RawOffer] = []
    offers_v2 = item.get("offersV2") or {}
    for listing in offers_v2.get("listings") or []:
        if not isinstance(listing, dict):
            continue
        p_info = listing.get("price") or {}
        money = p_info.get("money") if isinstance(p_info.get("money"), dict) else p_info
        price = clean_price((money or {}).get("amount"))
        if price is None:
            continue
        currency = str((money or {}).get("currency") or "TRY").upper()
        merchant = (listing.get("merchantInfo") or {}).get("name") or "Amazon.com.tr"
        avail = (listing.get("availability") or {}).get("type") or (listing.get("availability") or {}).get("message")
        offers.append(RawOffer(price=price, currency=currency, seller=str(merchant), url=detail_url, availability=str(avail) if avail else None))

    return RawListing(
        source_key=source_key,
        source_name=source_name,
        name=title.strip(),
        url=detail_url,
        page_url=detail_url,
        image_url=img_url if isinstance(img_url, str) else None,
        brand=brand.strip() if brand else None,
        model=model.strip() if model else None,
        sku=item.get("asin"),
        description=desc,
        specs=specs,
        offers=offers,
        retrieved_at=retrieved_at,
        detail_level="detail",
        source_type="retailer",
        aggregator=False,
    )


class AmazonTrAdapter:
    meta = AdapterMeta(
        key="amazon_tr",
        name="Amazon Türkiye (Creators API)",
        description="Official Amazon Creators API v1 catalog search (OAuth 2.0 client_credentials; requires affiliate API keys).",
        access_method="official_api",
        supports_categories=["tv", "laptop", "phone", "headphones", "*"],
        supports_keyword_search=True,
        requires_credentials=True,
        default_config={"marketplace": "www.amazon.com.tr", "max_queries": 2},
    )

    def __init__(self) -> None:
        self._token: str | None = None
        self._token_expires_at: float = 0.0

    def allowed_hosts(self, source: Source) -> set[str]:
        base_host = (urlparse(source.base_url).hostname or "www.amazon.com.tr").lower()
        return {base_host, "www.amazon.com.tr", "api.amazon.co.uk", "creatorsapi.amazon"}

    def credentials_status(self, settings: Settings, source: Source) -> tuple[bool, str | None]:
        partner_tag = (source.config or {}).get("partner_tag") or settings.amazon_partner_tag
        if settings.amazon_creators_credential_id and settings.amazon_creators_credential_secret and partner_tag:
            return True, None
        return (
            False,
            "Amazon Creators API credentials not configured (set DECIMATE_AMAZON_CREATORS_CREDENTIAL_ID, DECIMATE_AMAZON_CREATORS_CREDENTIAL_SECRET, and DECIMATE_AMAZON_PARTNER_TAG).",
        )

    def plan_step(
        self,
        source: Source,
        category: str,
        queries: list[str],
        requirements: list[dict[str, Any]],
        detail_limit: int,
    ) -> PlanStep | None:
        cfg = source.config or {}
        max_q = max(1, min(int(cfg.get("max_queries", 2)), 3))
        filters: dict[str, Any] = {}
        for r in requirements:
            if r.get("attribute") == "price_try" and r.get("kind") == RequirementKind.HARD.value and r.get("operator") in (Operator.LTE.value, Operator.LT.value):
                p = clean_price(r.get("value"))
                if p:
                    filters["maxPrice"] = int(p * 100)  # Creators API uses minor currency units (kurus)
        return PlanStep(
            source_key=source.key,
            method="api_search",
            category=category,
            queries=queries[:max_q] or [category],
            filters=filters,
            detail_limit=detail_limit,
        )

    async def _bearer_token(self, client: PoliteHttpClient, settings: Settings, hosts: set[str]) -> str:
        now = time.monotonic()
        if self._token and now < self._token_expires_at - 60:
            return self._token
        tok_hosts = hosts | {(urlparse(settings.amazon_creators_token_url).hostname or "").lower()}
        data = await client.post_form(
            settings.amazon_creators_token_url,
            {
                "grant_type": "client_credentials",
                "client_id": settings.amazon_creators_credential_id or "",
                "client_secret": settings.amazon_creators_credential_secret or "",
                "scope": settings.amazon_creators_scope,
            },
            allowed_hosts=tok_hosts,
        )
        token = data.get("access_token")
        if not isinstance(token, str) or not token:
            raise CredentialsMissing("Amazon Creators OAuth endpoint returned no access_token.")
        ttl = int(data.get("expires_in") or 3600)
        self._token = token
        self._token_expires_at = now + ttl
        return token

    async def discover(
        self,
        client: PoliteHttpClient,
        settings: Settings,
        source: Source,
        step: PlanStep,
        budget: RequestBudget,
    ) -> tuple[list[RawListing], list[str]]:
        ok, err = self.credentials_status(settings, source)
        if not ok:
            raise CredentialsMissing(err or "Amazon Creators API credentials missing.")

        cfg = source.config or {}
        marketplace = str(cfg.get("marketplace") or "www.amazon.com.tr")
        partner_tag = str(cfg.get("partner_tag") or settings.amazon_partner_tag)
        hosts = self.allowed_hosts(source) | {(urlparse(settings.amazon_creators_api_url).hostname or "").lower()}
        token = await self._bearer_token(client, settings, hosts)
        headers = {"Authorization": f"Bearer {token}", "x-marketplace": marketplace}

        listings: list[RawListing] = []
        seen_urls: set[str] = set()
        notes: list[str] = []
        for q in step.queries:
            budget.take()
            body: dict[str, Any] = {
                "keywords": q,
                "marketplace": marketplace,
                "partnerTag": partner_tag,
                "itemCount": 10,
                "resources": _SEARCH_RESOURCES,
            }
            if step.filters.get("maxPrice"):
                body["maxPrice"] = int(step.filters["maxPrice"])
            resp = await client.post_json(settings.amazon_creators_api_url, body, headers, allowed_hosts=hosts)
            items = ((resp.get("searchResult") or {}).get("items")) or []
            for item in items:
                if not isinstance(item, dict):
                    continue
                parsed = _parse_creators_item(
                    item,
                    source_key=source.key,
                    source_name=source.name,
                    api_url=settings.amazon_creators_api_url,
                    retrieved_at=client._clock(),
                )
                if parsed and parsed.url not in seen_urls:
                    seen_urls.add(parsed.url)
                    listings.append(parsed)
        if not listings:
            notes.append("Creators API search completed with 0 items.")
        return listings, notes

    async def test_connection(
        self,
        client: PoliteHttpClient,
        settings: Settings,
        source: Source,
        category: str = "tv",
        query: str | None = None,
    ) -> dict[str, Any]:
        ok, err = self.credentials_status(settings, source)
        if not ok:
            return {
                "ok": False,
                "status": "credentials_missing",
                "robots_allowed": True,
                "listings_found": 0,
                "sample_products": [],
                "error": err,
            }
        step = PlanStep(
            source_key=source.key,
            method="api_search",
            category=category,
            queries=[query or category],
            detail_limit=3,
        )
        listings, notes = await self.discover(client, settings, source, step, RequestBudget(3))
        return {
            "ok": len(listings) > 0,
            "status": "ok" if listings else "error",
            "robots_allowed": True,
            "url": settings.amazon_creators_api_url,
            "listings_found": len(listings),
            "sample_products": [
                {"name": x.name, "brand": x.brand, "price": min((o.price for o in x.offers if o.price), default=None), "url": x.url, "specs_count": len(x.specs)}
                for x in listings[:5]
            ],
            "error": None if listings else "; ".join(notes),
        }
