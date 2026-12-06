"""Official Amazon Creators API v1 adapter for Amazon Türkiye (www.amazon.com.tr)."""

from __future__ import annotations

import os
import time
from typing import Any
from urllib.parse import urlparse

from ...research_models import Brief
from ..html_parse import parse_price_try
from ..http import CredentialsMissingError, RequestBudget, ScrapingHttpClient
from ..models import RawOffer, RawProductListing, RawSpec, SourcePlanStep
from .base import AdapterMetadata, SourceConfigRecord, extract_key_value_text_specs

DEFAULT_TOKEN_URL = "https://api.amazon.co.uk/auth/o2/token"
DEFAULT_API_URL = "https://creatorsapi.amazon/catalog/v1/searchItems"
DEFAULT_SCOPE = "creatorsapi::default"

_RESOURCES = [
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
    return str(obj) if obj is not None else None


def _parse_creators_item(item: dict[str, Any], *, source: SourceConfigRecord, retrieved_at: Any) -> RawProductListing | None:
    info = item.get("itemInfo") or {}
    title = _display_val(info.get("title"))
    detail_url = item.get("detailPageURL")
    if not title or not isinstance(detail_url, str) or not detail_url.startswith("http"):
        return None
    byline = info.get("byLineInfo") or {}
    brand = _display_val(byline.get("brand")) or _display_val(byline.get("manufacturer"))
    mfg = info.get("manufactureInfo") or {}
    model = _display_val(mfg.get("model")) or _display_val(mfg.get("itemPartNumber")) or item.get("asin")

    primary = (item.get("images") or {}).get("primary") or {}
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
        for k in ("color", "size"):
            dv = _display_val(prod_info.get(k))
            if dv:
                specs.append(RawSpec(label=k.capitalize(), value=dv, origin="api"))

    features = info.get("features") or {}
    lines = features.get("displayValues") if isinstance(features, dict) else []
    desc = "\n".join(str(x) for x in lines) if isinstance(lines, list) else None
    if desc:
        specs.extend(extract_key_value_text_specs(desc))

    offers: list[RawOffer] = []
    for entry in (item.get("offersV2") or {}).get("listings") or []:
        if not isinstance(entry, dict):
            continue
        p_info = entry.get("price") or {}
        money = p_info.get("money") if isinstance(p_info.get("money"), dict) else p_info
        price = parse_price_try((money or {}).get("amount"))
        if price is None:
            continue
        currency = str((money or {}).get("currency") or "TRY").upper()
        merchant = (entry.get("merchantInfo") or {}).get("name") or "Amazon.com.tr"
        avail = (entry.get("availability") or {}).get("type") or (entry.get("availability") or {}).get("message")
        offers.append(RawOffer(price=price, currency=currency, seller=str(merchant), url=detail_url, availability=str(avail) if avail else None))

    return RawProductListing(
        source_key=source.key,
        source_name=source.name,
        name=title.strip(),
        url=detail_url,
        page_url=detail_url,
        image_url=img_url if isinstance(img_url, str) else None,
        brand=brand.strip() if brand else None,
        model_code=model.strip() if model else None,
        description=desc,
        specs=specs,
        offers=offers,
        retrieved_at=retrieved_at,
        detail_level="detail",
        aggregator=False,
    )


class AmazonTrAdapter:
    meta = AdapterMetadata(
        key="amazon_tr",
        name="Amazon Türkiye (Creators API)",
        description="Official Amazon Creators API v1 catalog search (OAuth 2.0 client_credentials; does not scrape Amazon HTML).",
        access_method="official_api",
        supports_categories=["television", "laptop", "smartphone", "headphones", "monitor", "other"],
        supports_keyword_search=True,
        requires_credentials=True,
        default_config={"marketplace": "www.amazon.com.tr", "max_queries": 2},
    )

    def __init__(self) -> None:
        self._token: str | None = None
        self._token_expires_at: float = 0.0

    def _creds(self, source: SourceConfigRecord) -> tuple[str, str, str]:
        cid = os.environ.get("DECIMATE_AMAZON_CREATORS_CREDENTIAL_ID", "").strip()
        csec = os.environ.get("DECIMATE_AMAZON_CREATORS_CREDENTIAL_SECRET", "").strip()
        ptag = ((source.config or {}).get("partner_tag") or os.environ.get("DECIMATE_AMAZON_PARTNER_TAG", "")).strip()
        return cid, csec, ptag

    def allowed_hosts(self, source: SourceConfigRecord) -> set[str]:
        base_host = (urlparse(source.base_url).hostname or "www.amazon.com.tr").lower()
        return {base_host, "www.amazon.com.tr", "api.amazon.co.uk", "creatorsapi.amazon"}

    def credentials_status(self, source: SourceConfigRecord) -> tuple[bool, str | None]:
        cid, csec, ptag = self._creds(source)
        if cid and csec and ptag:
            return True, None
        return (
            False,
            "Amazon Creators API credentials not configured (set DECIMATE_AMAZON_CREATORS_CREDENTIAL_ID, DECIMATE_AMAZON_CREATORS_CREDENTIAL_SECRET, and DECIMATE_AMAZON_PARTNER_TAG).",
        )

    def plan_step(
        self,
        source: SourceConfigRecord,
        brief: Brief,
        queries: list[str],
        detail_limit: int,
    ) -> SourcePlanStep | None:
        cfg = source.config or {}
        max_q = max(1, min(int(cfg.get("max_queries", 2)), 3))
        filters: dict[str, Any] = {}
        if brief.budget_try is not None:
            filters["maxPrice"] = int(brief.budget_try * 100)
        return SourcePlanStep(
            source_key=source.key,
            adapter=self.meta.key,
            method="api_search",
            category=brief.category,
            queries=queries[:max_q] or [brief.category],
            filters=filters,
            detail_limit=detail_limit,
        )

    async def _bearer(self, client: ScrapingHttpClient, hosts: set[str], cid: str, csec: str) -> str:
        now_ts = time.monotonic()
        if self._token and now_ts < self._token_expires_at - 60:
            return self._token
        token_url = os.environ.get("DECIMATE_AMAZON_CREATORS_TOKEN_URL", DEFAULT_TOKEN_URL)
        scope = os.environ.get("DECIMATE_AMAZON_CREATORS_SCOPE", DEFAULT_SCOPE)
        tok_hosts = hosts | {(urlparse(token_url).hostname or "").lower()}
        data = await client.post_form(
            token_url,
            {"grant_type": "client_credentials", "client_id": cid, "client_secret": csec, "scope": scope},
            allowed_hosts=tok_hosts,
        )
        tok = data.get("access_token")
        if not isinstance(tok, str) or not tok:
            raise CredentialsMissingError("Amazon OAuth endpoint did not return access_token.")
        self._token = tok
        self._token_expires_at = now_ts + int(data.get("expires_in") or 3600)
        return tok

    async def discover(
        self,
        client: ScrapingHttpClient,
        source: SourceConfigRecord,
        step: SourcePlanStep,
        budget: RequestBudget,
    ) -> tuple[list[RawProductListing], list[str]]:
        ok, err = self.credentials_status(source)
        if not ok:
            raise CredentialsMissingError(err or "Amazon Creators API credentials required.")
        cid, csec, ptag = self._creds(source)
        api_url = os.environ.get("DECIMATE_AMAZON_CREATORS_API_URL", DEFAULT_API_URL)
        marketplace = str((source.config or {}).get("marketplace") or "www.amazon.com.tr")
        hosts = self.allowed_hosts(source) | {(urlparse(api_url).hostname or "").lower()}
        token = await self._bearer(client, hosts, cid, csec)
        headers = {"Authorization": f"Bearer {token}", "x-marketplace": marketplace}

        listings: list[RawProductListing] = []
        seen: set[str] = set()
        for q in step.queries:
            budget.take()
            body: dict[str, Any] = {
                "keywords": q,
                "marketplace": marketplace,
                "partnerTag": ptag,
                "itemCount": 10,
                "resources": _RESOURCES,
            }
            if step.filters.get("maxPrice"):
                body["maxPrice"] = int(step.filters["maxPrice"])
            resp = await client.post_json(api_url, body, headers, allowed_hosts=hosts)
            items = ((resp.get("searchResult") or {}).get("items")) or []
            for item in items:
                if not isinstance(item, dict):
                    continue
                parsed = _parse_creators_item(item, source=source, retrieved_at=client.now())
                if parsed and parsed.url not in seen:
                    seen.add(parsed.url)
                    listings.append(parsed)
        notes = [] if listings else ["Creators API returned 0 items."]
        return listings, notes

    async def enrich_url(
        self,
        client: ScrapingHttpClient,
        source: SourceConfigRecord,
        product_url: str,
        budget: RequestBudget,
    ) -> RawProductListing | None:
        return None

    async def test_connection(
        self,
        client: ScrapingHttpClient,
        source: SourceConfigRecord,
        category: str = "television",
        query: str | None = None,
    ) -> dict[str, Any]:
        ok, err = self.credentials_status(source)
        if not ok:
            return {
                "ok": False,
                "status": "credentials_required",
                "robots_allowed": True,
                "listings_found": 0,
                "sample_products": [],
                "error": err,
            }
        step = SourcePlanStep(
            source_key=source.key,
            adapter=self.meta.key,
            method="api_search",
            category=category,
            queries=[query or category],
            detail_limit=3,
        )
        listings, notes = await self.discover(client, source, step, RequestBudget(3))
        return {
            "ok": len(listings) > 0,
            "status": "operational" if listings else "error",
            "robots_allowed": True,
            "url": os.environ.get("DECIMATE_AMAZON_CREATORS_API_URL", DEFAULT_API_URL),
            "listings_found": len(listings),
            "sample_products": [
                {"name": x.name, "brand": x.brand, "price": min((o.price for o in x.offers if o.price), default=None), "url": x.url, "specs_count": len(x.specs)}
                for x in listings[:5]
            ],
            "error": None if listings else "; ".join(notes),
        }
