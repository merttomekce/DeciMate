"""Watsons Türkiye site-specific cosmetics adapter (www.watsons.com.tr, SAP Commerce / Hybris).

Compliance notes:
* Respects robots.txt and edge WAF restrictions. When Akamai Bot Manager returns HTTP 403 Access Denied
  to automated HTTP clients, AccessRestrictedError propagates honestly without bypass or fabricated data.
* Supports SAP Commerce JSON/OCC product payloads as well as schema.org JSON-LD and HTML cards/facets
  whenever access is permitted.
"""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote_plus, urljoin, urlparse

from ...budget_intent import normalized
from ...research_models import Brief
from ..filters import apply_discovered_filters, discover_page_filters
from ..html_parse import extract_jsonld_objects, extract_product_cards, parse_price_try
from ..http import (
    AccessRestrictedError,
    BudgetExceededError,
    NetworkFetchError,
    RequestBudget,
    RobotsDisallowedError,
    ScrapingHttpClient,
)
from ..models import RawOffer, RawProductListing, RawSpec, SourcePlanStep
from .base import (
    AdapterMetadata,
    SourceConfigRecord,
    extract_html_table_specs,
    extract_key_value_text_specs,
    listing_from_product_jsonld,
    listings_from_itemlist,
    rank_listings_for_brief,
)

DEFAULT_CATEGORY_PATHS: dict[str, str] = {
    "makeup": "/makyaj",
    "makyaj": "/makyaj",
    "foundation": "/makyaj/yuz/fondoten",
    "fondöten": "/makyaj/yuz/fondoten",
    "concealer": "/makyaj/yuz/kapatici",
    "mascara": "/makyaj/goz/maskara",
    "lipstick": "/makyaj/dudak/ruj",
    "blush": "/makyaj/yuz/allik",
    "powder": "/makyaj/yuz/pudra",
    "skincare": "/cilt-bakimi",
    "moisturizer": "/cilt-bakimi",
    "face cream": "/cilt-bakimi",
    "shampoo": "/sac-bakimi/sampuan",
    "hair care": "/sac-bakimi",
    "personal care": "/kisisel-bakim",
}


def _parse_watsons_occ(payload: dict[str, Any], *, base: str, page_url: str, source: SourceConfigRecord, retrieved_at: Any, category_hint: str) -> list[RawProductListing]:
    items = payload.get("products") or []
    out: list[RawProductListing] = []
    for p in items:
        if not isinstance(p, dict):
            continue
        name = str(p.get("name") or "").strip()
        rel_url = str(p.get("url") or "").strip()
        if not name or not rel_url:
            continue
        prod_url = urljoin(base + "/", rel_url.lstrip("/"))
        p_info = p.get("price") or {}
        price = parse_price_try(p_info.get("value") if isinstance(p_info, dict) else p_info)
        orig_info = p.get("basePrice") or p.get("strikeThroughPrice") or {}
        orig_price = parse_price_try(orig_info.get("value") if isinstance(orig_info, dict) else orig_info)
        if orig_price and price and orig_price <= price:
            orig_price = None
        brand = str(p.get("masterBrand", {}).get("name") if isinstance(p.get("masterBrand"), dict) else (p.get("brand") or "")).strip() or None
        stock = ((p.get("stock") or {}).get("stockLevelStatus")) if isinstance(p.get("stock"), dict) else None
        imgs = p.get("images") or []
        img_url = None
        if isinstance(imgs, list) and imgs and isinstance(imgs[0], dict):
            raw_img = imgs[0].get("url")
            if isinstance(raw_img, str):
                img_url = urljoin(base, raw_img)
        variants = [
            str(v.get("value") or v.get("name")).strip()
            for v in (p.get("variantOptions") or [])
            if isinstance(v, dict) and (v.get("value") or v.get("name"))
        ][:20]
        specs: list[RawSpec] = []
        desc = str(p.get("summary") or p.get("description") or "").strip() or None
        if desc:
            specs.extend(extract_key_value_text_specs(desc))
        out.append(
            RawProductListing(
                source_key=source.key,
                source_name=source.name,
                name=name[:240],
                url=prod_url,
                page_url=page_url,
                image_url=img_url,
                brand=brand,
                model_code=str(p.get("code") or "") or None,
                category_hint=category_hint,
                variants=variants,
                availability=str(stock) if stock else None,
                description=desc,
                specs=specs,
                offers=[RawOffer(price=price, original_price=orig_price, currency="TRY", seller="Watsons Türkiye", url=prod_url, availability=str(stock) if stock else None)] if price else [],
                retrieved_at=retrieved_at,
                detail_level="listing",
                aggregator=False,
            )
        )
    return out


class WatsonsAdapter:
    meta = AdapterMetadata(
        key="watsons_tr",
        name="Watsons Türkiye",
        description="Site-specific cosmetics adapter for Watsons Türkiye (reports Akamai HTTP 403 access restrictions honestly without bypass).",
        access_method="structured_html",
        supports_categories=list(DEFAULT_CATEGORY_PATHS.keys()) + ["*"],
        supports_keyword_search=True,
        requires_credentials=False,
        default_config={"min_interval": 3.5, "detail_limit": 4, "category_paths": DEFAULT_CATEGORY_PATHS},
    )

    def allowed_hosts(self, source: SourceConfigRecord) -> set[str]:
        host = (urlparse(source.base_url).hostname or "www.watsons.com.tr").lower()
        return {host, "www.watsons.com.tr", "watsons.com.tr"}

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
        cfg = source.config or {}
        cat_paths = {**DEFAULT_CATEGORY_PATHS, **(cfg.get("category_paths") or {})}
        path = cat_paths.get(normalized(brief.category).strip())
        return SourcePlanStep(
            source_key=source.key,
            adapter=self.meta.key,
            method="keyword_search" if not path else "category_listing",
            scraping_strategy="site_specific",
            category=brief.category,
            paths=[path] if path else [],
            queries=queries[:1] or [brief.category],
            filters={
                "budget_try": brief.budget_try,
                "min_budget_try": brief.min_budget_try,
                "requirements": [
                    {"name": r.name, "value": r.value, "required": r.required, "comparison": r.comparison}
                    for r in brief.requirements
                ],
            },
            max_pages=1,
            detail_limit=max(1, min(int(cfg.get("detail_limit", detail_limit)), 5)),
        )

    async def discover(
        self,
        client: ScrapingHttpClient,
        source: SourceConfigRecord,
        step: SourcePlanStep,
        budget: RequestBudget,
    ) -> tuple[list[RawProductListing], list[str]]:
        cfg = source.config or {}
        min_interval = max(float(cfg.get("min_interval", 3.5)), 2.5)
        hosts = self.allowed_hosts(source)
        base = source.base_url.rstrip("/")
        notes: list[str] = []

        url = (
            urljoin(base + "/", step.paths[0].lstrip("/"))
            if step.method == "category_listing" and step.paths
            else f"{base}/arama?q={quote_plus(step.queries[0] if step.queries else step.category)}"
        )
        res = await client.get(url, allowed_hosts=hosts, min_interval=min_interval, budget=budget)
        active_html = res.text
        active_url = res.final_url
        retrieved_at = res.retrieved_at

        # Support JSON OCC responses transparently when served
        if "json" in res.content_type.lower() or active_html.lstrip().startswith("{"):
            try:
                listings = _parse_watsons_occ(json.loads(active_html), base=base, page_url=active_url, source=source, retrieved_at=retrieved_at, category_hint=step.category)
                return listings, notes
            except ValueError:
                pass

        if step.filters.get("requirements") or step.filters.get("budget_try"):
            groups = discover_page_filters(active_html, active_url)
            f_res = apply_discovered_filters(step.filters, groups, active_url)
            notes.extend(f"applied_filter:{a}" for a in f_res.applied_filters)
            notes.extend(f"unsupported_filter:{u}" for u in f_res.unsupported_filters)
            if f_res.filtered_url and await client.can_fetch(f_res.filtered_url, allowed_hosts=hosts):
                try:
                    fp = await client.get(f_res.filtered_url, allowed_hosts=hosts, min_interval=min_interval, budget=budget)
                    active_html, active_url, retrieved_at = fp.text, fp.final_url, fp.retrieved_at
                except (BudgetExceededError, RobotsDisallowedError, NetworkFetchError, AccessRestrictedError) as exc:
                    notes.append(f"Skipped filtered fetch: {exc}")

        listings = listings_from_itemlist(
            extract_jsonld_objects(active_html),
            source_key=source.key,
            source_name=source.name,
            page_url=active_url,
            retrieved_at=retrieved_at,
            aggregator=False,
        ) or [
            RawProductListing(
                source_key=source.key,
                source_name=source.name,
                name=c["name"],
                url=c["url"],
                page_url=active_url,
                image_url=c.get("image_url"),
                category_hint=step.category,
                offers=[RawOffer(price=c["price"], original_price=c.get("original_price"), currency="TRY", seller="Watsons Türkiye", url=c["url"])] if c.get("price") else [],
                retrieved_at=retrieved_at,
                detail_level="listing",
                aggregator=False,
            )
            for c in extract_product_cards(active_html, active_url)
            if c["price"] is not None or c["product_marker"]
        ]
        if not listings:
            return [], ["Watsons page returned HTTP 200 without extractable product items."]
        if step.detail_limit <= 0:
            return listings, notes

        by_url = {item.url: item for item in listings}
        for item in rank_listings_for_brief(listings, step.filters.get("budget_try"), None, step.queries, step.detail_limit):
            if not item.url or item.url == item.page_url:
                continue
            try:
                d_res = await client.get(item.url, allowed_hosts=hosts, min_interval=min_interval, budget=budget)
            except (BudgetExceededError, RobotsDisallowedError, AccessRestrictedError, NetworkFetchError):
                break
            detail = listing_from_product_jsonld(extract_jsonld_objects(d_res.text), source_key=source.key, source_name=source.name, page_url=d_res.final_url, retrieved_at=d_res.retrieved_at, aggregator=False)
            if detail:
                detail.specs.extend(extract_html_table_specs(d_res.text))
                if not detail.category_hint:
                    detail.category_hint = step.category
                by_url[item.url] = detail
        return list(by_url.values()), notes

    async def enrich_url(
        self,
        client: ScrapingHttpClient,
        source: SourceConfigRecord,
        product_url: str,
        budget: RequestBudget,
    ) -> RawProductListing | None:
        cfg = source.config or {}
        res = await client.get(product_url, allowed_hosts=self.allowed_hosts(source), min_interval=max(float(cfg.get("min_interval", 3.5)), 2.5), budget=budget)
        return listing_from_product_jsonld(extract_jsonld_objects(res.text), source_key=source.key, source_name=source.name, page_url=res.final_url, retrieved_at=res.retrieved_at, aggregator=False)

    async def test_connection(
        self,
        client: ScrapingHttpClient,
        source: SourceConfigRecord,
        category: str = "foundation",
        query: str | None = None,
    ) -> dict[str, Any]:
        override = None
        if not query and normalized(category).strip() in {"television", "laptop", "smartphone", "headphones", "monitor", "keyboard", "mechanical keyboard", "gaming keyboard", "mouse", "office chair", "coffee machine", "other", ""}:
            category = "foundation"
            override = "foundation"
        step = SourcePlanStep(
            source_key=source.key,
            adapter=self.meta.key,
            method="category_listing",
            scraping_strategy="site_specific",
            category=category,
            paths=[DEFAULT_CATEGORY_PATHS.get(normalized(category).strip(), "/makyaj")],
            queries=[query or category],
            detail_limit=0,
        )
        listings, notes = await self.discover(client, source, step, RequestBudget(2))
        return {
            "ok": len(listings) > 0,
            "status": "operational" if listings else "error",
            "robots_allowed": True,
            "tested_category_override": override,
            "listings_found": len(listings),
            "sample_products": [
                {"name": x.name, "brand": x.brand, "price": min((o.price for o in x.offers if o.price), default=None), "url": x.url, "specs_count": len(x.specs)}
                for x in listings[:5]
            ],
            "error": None if listings else "; ".join(notes),
        }
