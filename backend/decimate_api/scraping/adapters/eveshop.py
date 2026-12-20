"""Eve Shop site-specific cosmetics adapter (www.eveshop.com.tr, Shopify platform).

Compliance notes:
* eveshop.com.tr/robots.txt permits /search/suggest.json, /products/, and /collections/, while disallowing
  multi-filter URLs (/collections/*filter*&*filter*) and *sort_by*.
* Using Shopify's structured predictive search endpoint (/search/suggest.json?q=...&resources[type]=product)
  retrieves real product records (vendor/brand, price, compare_at_price, availability, image, URL, type,
  tags, and full description body) in a single polite request without tripping Shopify HTML burst 429 limits.
"""

from __future__ import annotations

import html as html_lib
import json
import re
from typing import Any
from urllib.parse import quote_plus, urljoin, urlparse

from ...budget_intent import normalized
from ...research_models import Brief
from ..html_parse import parse_price_try
from ..http import RequestBudget, ScrapingHttpClient
from ..models import RawOffer, RawProductListing, RawSpec, SourcePlanStep
from .base import AdapterMetadata, SourceConfigRecord, extract_key_value_text_specs

_COSMETICS_QUERY_MAP = {
    "foundation": "fondöten",
    "concealer": "kapatıcı",
    "mascara": "maskara",
    "lipstick": "ruj",
    "liquid lipstick": "likit ruj",
    "blush": "allık",
    "powder": "pudra",
    "eyeshadow": "far paleti",
    "skincare": "cilt bakım",
    "skincare moisturizer": "nemlendirici",
    "moisturizer": "nemlendirici",
    "face cream": "yüz kremi",
    "yüz kremi": "yüz kremi",
    "shampoo": "şampuan",
    "şampuan": "şampuan",
    "conditioner": "saç kremi",
    "sunscreen": "güneş kremi",
    "serum": "serum",
    "cleanser": "temizleme jeli",
    "hair care": "saç bakım",
    "perfume": "parfüm",
    "makeup": "makyaj",
}
_NON_COSMETICS_TEST_CATEGORIES = {
    "television", "laptop", "smartphone", "headphones", "monitor", "keyboard",
    "mechanical keyboard", "gaming keyboard", "mouse", "office chair", "coffee machine", "other", "",
}
_TAG_RE = re.compile(r"<[^>]+>")


def _strip_html(text: str) -> str:
    return " ".join(html_lib.unescape(_TAG_RE.sub(" ", text)).split())


def _parse_suggest_products(
    payload: dict[str, Any],
    *,
    base: str,
    page_url: str,
    source: SourceConfigRecord,
    retrieved_at: Any,
    category_hint: str,
) -> list[RawProductListing]:
    products = ((payload.get("resources") or {}).get("results") or {}).get("products") or []
    out: list[RawProductListing] = []
    seen: set[str] = set()
    for p in products:
        if not isinstance(p, dict):
            continue
        title = str(p.get("title") or "").strip()
        raw_url = str(p.get("url") or "").strip()
        if not title or not raw_url:
            continue
        # Strip tracking query parameters from Shopify suggest URLs.
        clean_path = urlparse(raw_url).path or raw_url
        prod_url = urljoin(base + "/", clean_path.lstrip("/"))
        if prod_url in seen:
            continue
        seen.add(prod_url)

        brand = str(p.get("vendor") or "").strip() or None
        price = parse_price_try(p.get("price") or p.get("price_min"))
        orig_raw = parse_price_try(p.get("compare_at_price_max") or p.get("compare_at_price_min"))
        orig_price = orig_raw if orig_raw and price and orig_raw > price else None
        available = p.get("available")
        avail_str = "InStock" if available is True else ("OutOfStock" if available is False else None)

        img = p.get("image")
        if not img and isinstance(p.get("featured_image"), dict):
            img = p["featured_image"].get("url")
        img_url = ("https:" + img) if isinstance(img, str) and img.startswith("//") else (str(img) if isinstance(img, str) and img.startswith("http") else None)

        body = _strip_html(str(p.get("body") or "")) or None
        specs: list[RawSpec] = []
        if body:
            specs.extend(extract_key_value_text_specs(body))
        ptype = str(p.get("type") or "").strip()
        if ptype:
            specs.append(RawSpec(label="Category", value=ptype, origin="structured"))
        tags = p.get("tags")
        if isinstance(tags, list) and tags:
            clean_tags = [str(t).strip() for t in tags if str(t).strip()][:8]
            if clean_tags:
                specs.append(RawSpec(label="Tags", value=", ".join(clean_tags), origin="structured"))

        offers: list[RawOffer] = []
        if price is not None:
            offers.append(
                RawOffer(
                    price=price,
                    original_price=orig_price,
                    currency="TRY",
                    seller="Eve Shop",
                    url=prod_url,
                    availability=avail_str,
                )
            )
        out.append(
            RawProductListing(
                source_key=source.key,
                source_name=source.name,
                name=title[:240],
                url=prod_url,
                page_url=page_url,
                image_url=img_url,
                brand=brand,
                model_code=str(p.get("id") or p.get("handle") or "") or None,
                category_hint=ptype or category_hint,
                availability=avail_str,
                description=body[:600] if body else None,
                specs=specs,
                offers=offers,
                retrieved_at=retrieved_at,
                detail_level="detail" if body else "listing",
                aggregator=False,
            )
        )
    return out


class EveShopAdapter:
    meta = AdapterMetadata(
        key="eveshop_tr",
        name="Eve Shop",
        description="Uses Eve Shop's robots-permitted Shopify predictive search JSON API for structured cosmetics discovery.",
        access_method="structured_html",
        supports_categories=list(_COSMETICS_QUERY_MAP.keys()) + ["*"],
        supports_keyword_search=True,
        requires_credentials=False,
        default_config={"min_interval": 4.0, "max_queries": 1, "limit": 10},
    )

    def allowed_hosts(self, source: SourceConfigRecord) -> set[str]:
        host = (urlparse(source.base_url).hostname or "www.eveshop.com.tr").lower()
        return {host, "www.eveshop.com.tr", "eveshop.com.tr"}

    def credentials_status(self, source: SourceConfigRecord) -> tuple[bool, str | None]:
        return True, None

    def plan_step(
        self,
        source: SourceConfigRecord,
        brief: Brief,
        queries: list[str],
        detail_limit: int,
    ) -> SourcePlanStep | None:
        if brief.category in ("television", "laptop", "smartphone", "headphones", "monitor", "keyboard", "mechanical keyboard", "gaming keyboard", "mouse", "office chair", "coffee machine"):
            return None
        mapped = _COSMETICS_QUERY_MAP.get(normalized(brief.category).strip())
        clean_q = mapped or (queries[0] if queries else brief.category)
        return SourcePlanStep(
            source_key=source.key,
            adapter=self.meta.key,
            method="keyword_search",
            scraping_strategy="site_specific",
            category=brief.category,
            queries=[clean_q],
            filters={
                "budget_try": brief.budget_try,
                "min_budget_try": brief.min_budget_try,
                "requirements": [
                    {"name": r.name, "value": r.value, "required": r.required, "comparison": r.comparison}
                    for r in brief.requirements
                ],
            },
            max_pages=1,
            detail_limit=0,
        )

    async def discover(
        self,
        client: ScrapingHttpClient,
        source: SourceConfigRecord,
        step: SourcePlanStep,
        budget: RequestBudget,
    ) -> tuple[list[RawProductListing], list[str]]:
        cfg = source.config or {}
        min_interval = max(float(cfg.get("min_interval", 4.0)), 3.0)
        limit = max(1, min(int(cfg.get("limit", 10)), 10))
        base = source.base_url.rstrip("/")
        q = (step.queries[0] if step.queries else step.category).strip()
        brand_hint = next(
            (str(r.get("value")).strip() for r in (step.filters.get("requirements") or [])
             if isinstance(r, dict) and str(r.get("name") or "").casefold() in ("brand", "marka") and r.get("value")),
            None,
        )
        notes: list[str] = []
        listings: list[RawProductListing] = []
        search_candidates = [f"{brand_hint} {q}"] if brand_hint else []
        search_candidates.append(q)
        for attempt_q in search_candidates:
            suggest_url = f"{base}/search/suggest.json?q={quote_plus(attempt_q)}&resources[type]=product&resources[limit]={limit}"
            res = await client.get(suggest_url, allowed_hosts=self.allowed_hosts(source), min_interval=min_interval, budget=budget)
            try:
                payload = json.loads(res.text)
            except ValueError:
                return [], ["Eve Shop suggest.json returned invalid JSON."]
            listings = _parse_suggest_products(
                payload,
                base=base,
                page_url=res.final_url,
                source=source,
                retrieved_at=res.retrieved_at,
                category_hint=step.category,
            )
            if listings:
                if brand_hint and attempt_q.startswith(brand_hint):
                    notes.append(f"applied_filter:Brand={brand_hint}")
                break
        # Report requested filters that Shopify suggest.json cannot apply server-side (kept for evaluation).
        for req in step.filters.get("requirements") or []:
            if isinstance(req, dict) and req.get("name") and req.get("value"):
                if not (brand_hint and str(req.get("name")).casefold() in ("brand", "marka") and f"applied_filter:Brand={brand_hint}" in notes):
                    notes.append(f"unsupported_filter:{req['name']}={req['value']}")
        if not listings:
            notes.append(f"Eve Shop predictive search returned 0 products for '{q}'.")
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
        category: str = "foundation",
        query: str | None = None,
    ) -> dict[str, Any]:
        override = None
        if not query and normalized(category).strip() in _NON_COSMETICS_TEST_CATEGORIES:
            category = "foundation"
            override = "foundation"
        q = query or _COSMETICS_QUERY_MAP.get(normalized(category).strip(), category)
        step = SourcePlanStep(
            source_key=source.key,
            adapter=self.meta.key,
            method="keyword_search",
            scraping_strategy="site_specific",
            category=category,
            queries=[q],
            detail_limit=0,
        )
        listings, notes = await self.discover(client, source, step, RequestBudget(2))
        return {
            "ok": len(listings) > 0,
            "status": "operational" if listings else "error",
            "robots_allowed": True,
            "tested_category_override": override,
            "http_status": client.last_fetch_meta.get("status"),
            "url": f"{source.base_url.rstrip('/')}/search/suggest.json?q={quote_plus(q)}",
            "listings_found": len(listings),
            "sample_products": [
                {"name": x.name, "brand": x.brand, "price": min((o.price for o in x.offers if o.price), default=None), "url": x.url, "specs_count": len(x.specs)}
                for x in listings[:5]
            ],
            "error": None if listings else "; ".join(notes),
        }
