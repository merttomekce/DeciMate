"""Sephora Türkiye site-specific cosmetics adapter (www.sephora.com.tr, Salesforce Commerce Cloud).

Compliance notes:
* Respects robots.txt and edge WAF restrictions. When Akamai Bot Manager returns HTTP 403 Access Denied
  to automated HTTP clients, AccessRestrictedError propagates honestly without bypass or fabricated data.
* Supports SFCC Demandware search/category HTML, JSON-LD Product/ItemList, shade/variant swatches,
  and dynamic prefn/prefv filter discovery whenever access is permitted.
"""

from __future__ import annotations

import html as html_lib
import re
from typing import Any
from urllib.parse import quote_plus, urljoin, urlparse

from ...budget_intent import normalized
from ...research_models import Brief
from ..filters import apply_discovered_filters, discover_page_filters
from ..html_parse import extract_jsonld_objects, extract_product_cards
from ..http import (
    AccessRestrictedError,
    BudgetExceededError,
    NetworkFetchError,
    RequestBudget,
    RobotsDisallowedError,
    ScrapingHttpClient,
)
from ..models import RawOffer, RawProductListing, SourcePlanStep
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
    "makeup": "/makyaj/",
    "makyaj": "/makyaj/",
    "foundation": "/makyaj/yuz/fondoten/",
    "fondöten": "/makyaj/yuz/fondoten/",
    "concealer": "/makyaj/yuz/kapatici/",
    "lipstick": "/makyaj/dudak/ruj/",
    "mascara": "/makyaj/goz/maskara/",
    "blush": "/makyaj/yuz/allik/",
    "powder": "/makyaj/yuz/pudra/",
    "skincare": "/cilt-bakimi/",
    "moisturizer": "/cilt-bakimi/",
    "face cream": "/cilt-bakimi/",
    "shampoo": "/sac-bakimi/",
    "perfume": "/parfum/",
    "parfüm": "/parfum/",
}

_SWATCH_RE = re.compile(r'data-swatch-label="([^"]+)"|class="[^"]*swatch[^"]*"[^>]*title="([^"]+)"', re.I)


def _extract_shades(raw_html: str) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for m in _SWATCH_RE.finditer(raw_html):
        val = html_lib.unescape(m.group(1) or m.group(2) or "").strip()
        if val and val.casefold() not in seen and len(val) <= 40:
            seen.add(val.casefold())
            out.append(val)
        if len(out) >= 24:
            break
    return out


def _resolve_category_path(category: str, queries: list[str], cat_paths: dict[str, str]) -> str | None:
    keys = [category, *queries]
    for k in keys:
        kn = normalized(k).strip()
        if kn in cat_paths:
            return cat_paths[kn]
    for k in keys:
        kn = normalized(k).strip()
        for map_key, path in cat_paths.items():
            if len(map_key) >= 3 and (map_key in kn or kn in map_key):
                return path
    return None


class SephoraTrAdapter:
    meta = AdapterMetadata(
        key="sephora_tr",
        name="Sephora Türkiye",
        description="Site-specific cosmetics adapter for Sephora Türkiye (reports Akamai HTTP 403 access restrictions honestly without bypass).",
        access_method="structured_html",
        supports_categories=list(DEFAULT_CATEGORY_PATHS.keys()) + ["*"],
        supports_keyword_search=True,
        requires_credentials=False,
        default_config={"min_interval": 3.5, "detail_limit": 4, "category_paths": DEFAULT_CATEGORY_PATHS},
    )

    def allowed_hosts(self, source: SourceConfigRecord) -> set[str]:
        host = (urlparse(source.base_url).hostname or "www.sephora.com.tr").lower()
        return {host, "www.sephora.com.tr", "sephora.com.tr"}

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
        path = _resolve_category_path(brief.category, queries, cat_paths)
        return SourcePlanStep(
            source_key=source.key,
            adapter=self.meta.key,
            method="category_listing" if path else "keyword_search",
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
            max_pages=max(1, min(int(cfg.get("max_pages", 2)), 2)),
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
                offers=[RawOffer(price=c["price"], original_price=c.get("original_price"), currency="TRY", seller="Sephora Türkiye", url=c["url"])] if c.get("price") else [],
                retrieved_at=retrieved_at,
                detail_level="listing",
                aggregator=False,
            )
            for c in extract_product_cards(active_html, active_url)
            if c["price"] is not None or c["product_marker"]
        ]
        if not listings:
            return [], ["Sephora Türkiye page returned HTTP 200 without extractable product items."]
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
                shades = _extract_shades(d_res.text)
                if shades:
                    detail.variants = shades
                detail.specs.extend(extract_html_table_specs(d_res.text))
                if detail.description:
                    detail.specs.extend(extract_key_value_text_specs(detail.description))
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
        detail = listing_from_product_jsonld(extract_jsonld_objects(res.text), source_key=source.key, source_name=source.name, page_url=res.final_url, retrieved_at=res.retrieved_at, aggregator=False)
        if detail:
            shades = _extract_shades(res.text)
            if shades:
                detail.variants = shades
        return detail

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
            paths=[DEFAULT_CATEGORY_PATHS.get(normalized(category).strip(), "/makyaj/")],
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
