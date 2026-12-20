"""Rossmann Türkiye site-specific cosmetics adapter (www.rossmann.com.tr).

Compliance notes:
* rossmann.com.tr/robots.txt disallows /catalogsearch/result/*, *?categoryId*, *?dir*, and *product_list_dir*.
* RossmannAdapter navigates permitted category pages (/makyaj/fondoten, /makyaj/maskara-ve-rimel, etc.),
  dynamically discovers and applies permitted facet filters (?filters[brand.f]=..., ?filters[spec.f]=...,
  ?filters[mnm_stock_status.f]=...) while strictly stripping any disallowed `dir=` or `categoryId=` params,
  and enriches product detail pages (...-p-<sku>) via schema.org Product JSON-LD.
"""

from __future__ import annotations

import html as html_lib
import re
from typing import Any
from urllib.parse import urljoin, urlparse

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
    "makeup": "/makyaj",
    "makyaj": "/makyaj",
    "foundation": "/makyaj/fondoten",
    "fondöten": "/makyaj/fondoten",
    "concealer": "/makyaj/kapatici",
    "kapatıcı": "/makyaj/kapatici",
    "powder": "/makyaj/pudra",
    "pudra": "/makyaj/pudra",
    "blush": "/makyaj/allik",
    "allık": "/makyaj/allik",
    "bb cream": "/makyaj/bb-ve-cc-kremler",
    "mascara": "/makyaj/maskara-ve-rimel",
    "maskara": "/makyaj/maskara-ve-rimel",
    "lipstick": "/makyaj/ruj",
    "ruj": "/makyaj/ruj",
    "liquid lipstick": "/makyaj/likit-ruj",
    "likit ruj": "/makyaj/likit-ruj",
    "eyeliner": "/makyaj/eyeliner",
    "eyeshadow": "/makyaj/far-paletleri",
    "far paleti": "/makyaj/far-paletleri",
    "skincare": "/cilt-bakimi",
    "cilt bakımı": "/cilt-bakimi",
    "skincare moisturizer": "/cilt-bakimi/nemlendiriciler",
    "moisturizer": "/cilt-bakimi/nemlendiriciler",
    "nemlendirici": "/cilt-bakimi/nemlendiriciler",
    "face cream": "/cilt-bakimi/yuz-bakimi",
    "yüz kremi": "/cilt-bakimi/yuz-bakimi",
    "shampoo": "/kisisel-bakim/sampuan",
    "şampuan": "/kisisel-bakim/sampuan",
    "conditioner": "/kisisel-bakim/sac-kremi",
    "sunscreen": "/cilt-bakimi/gunes-kremi",
    "hair care": "/kisisel-bakim/sac-bakim",
    "saç bakımı": "/kisisel-bakim/sac-bakim",
    "personal care": "/kisisel-bakim",
    "kişisel bakım": "/kisisel-bakim",
    "perfume": "/parfum",
    "parfüm": "/parfum",
}
_NON_COSMETICS_TEST_CATEGORIES = {
    "television", "laptop", "smartphone", "headphones", "monitor", "keyboard",
    "mechanical keyboard", "gaming keyboard", "mouse", "office chair", "coffee machine", "other", "",
}

_ROSS_PROD_RE = re.compile(r'<a[^>]+href="([^"]*?-p-([a-z0-9]+))"[^>]*>(.*?)</a>', re.I | re.S)
_ROSS_ITEM_LINK_RE = re.compile(
    r'<a[^>]+class="[^"]*product-item-link[^"]*"[^>]+href="([^"]*?-p-([a-z0-9]+))"[^>]*>(.*?)</a>',
    re.I | re.S,
)
_ROSS_SPLIT_PRICE_RE = re.compile(r"(\d{1,5}(?:[.,]\d{3})*)\s*,\s*(\d{2})\s*(?:TL|TRY|₺)", re.I)
_TAG_RE = re.compile(r"<[^>]+>")
_PRICE_RE = re.compile(r"(\d[\d.\s,]*\s*(?:TL|TRY|₺))", re.I)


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


def _extract_rossmann_listings(raw_html: str, *, page_url: str, source: SourceConfigRecord, retrieved_at: Any, category_hint: str) -> list[RawProductListing]:
    base = "https://www.rossmann.com.tr"
    found = listings_from_itemlist(
        extract_jsonld_objects(raw_html),
        source_key=source.key,
        source_name=source.name,
        page_url=page_url,
        retrieved_at=retrieved_at,
        aggregator=False,
    )
    if found:
        return [item.model_copy(update={"category_hint": category_hint}) for item in found]

    # Prefer Rossmann's semantic product-item-link anchors (captures brand + clean title + split-span price).
    out: list[RawProductListing] = []
    seen: set[str] = set()
    item_matches = list(_ROSS_ITEM_LINK_RE.finditer(raw_html))
    matches = item_matches if item_matches else list(_ROSS_PROD_RE.finditer(raw_html))
    using_item_links = bool(item_matches)

    for m in matches:
        href, sku, inner = m.group(1), m.group(2), m.group(3)
        abs_url = urljoin(base + "/", href.lstrip("/"))
        if abs_url in seen:
            continue
        title = " ".join(html_lib.unescape(_TAG_RE.sub(" ", inner)).split())
        if len(title) < 4:
            if using_item_links:
                continue
            # Skip empty image-wrapper anchors before trying text links for the same URL
            continue
        brand: str | None = None
        img_url: str | None = None
        if using_item_links:
            before = raw_html[max(0, m.start() - 1600): m.start()]
            brand_m = re.findall(r'<a[^>]+href="/?[^"]*?-p-' + re.escape(sku) + r'"[^>]*>([^<]+)</a>', before, re.I)
            if brand_m:
                cand_brand = html_lib.unescape(brand_m[-1]).strip()
                if 1 < len(cand_brand) <= 40:
                    brand = cand_brand
                    if cand_brand.casefold() not in title.casefold():
                        title = f"{cand_brand} {title}"
            imgs = re.findall(r'<img[^>]+(?:data-src|src)="(https://cdn\.rossmann\.com\.tr/[^"]+)"', before, re.I)
            if imgs:
                img_url = html_lib.unescape(imgs[-1])
        # Peek snippet below the link for Rossmann split-span prices (e.g. <span>366,</span><span>90</span><span>TL</span>)
        snippet_text = " ".join(html_lib.unescape(_TAG_RE.sub(" ", raw_html[m.start(): min(len(raw_html), m.end() + 3000)])).split())
        prices: list[float] = []
        for pm in _ROSS_SPLIT_PRICE_RE.finditer(snippet_text):
            val_str = f"{pm.group(1).replace('.', '')}.{pm.group(2)}"
            try:
                p = float(val_str)
                if 5 <= p < 100_000_000:
                    prices.append(p)
            except ValueError:
                pass
        if not prices:
            for pm in _PRICE_RE.finditer(snippet_text):
                p = parse_price_try(pm.group(1))
                if p and p >= 5:
                    prices.append(p)
        offers: list[RawOffer] = []
        if prices:
            offers.append(
                RawOffer(
                    price=prices[0],
                    original_price=max(prices) if len(prices) >= 2 and max(prices) > prices[0] else None,
                    currency="TRY",
                    seller="Rossmann Türkiye",
                    url=abs_url,
                )
            )
        seen.add(abs_url)
        out.append(
            RawProductListing(
                source_key=source.key,
                source_name=source.name,
                name=title[:240],
                url=abs_url,
                page_url=page_url,
                image_url=img_url,
                brand=brand,
                model_code=sku.upper(),
                category_hint=category_hint,
                offers=offers,
                retrieved_at=retrieved_at,
                detail_level="listing",
                aggregator=False,
            )
        )
    if out:
        return out

    return [
        RawProductListing(
            source_key=source.key,
            source_name=source.name,
            name=c["name"],
            url=c["url"],
            page_url=page_url,
            image_url=c.get("image_url"),
            category_hint=category_hint,
            offers=[RawOffer(price=c["price"], original_price=c.get("original_price"), currency="TRY", url=c["url"])] if c.get("price") else [],
            retrieved_at=retrieved_at,
            detail_level="listing",
            aggregator=False,
        )
        for c in extract_product_cards(raw_html, page_url)
        if c["price"] is not None or c["product_marker"]
    ]


class RossmannAdapter:
    meta = AdapterMetadata(
        key="rossmann_tr",
        name="Rossmann Türkiye",
        description="Robots-compliant cosmetics category, dynamic facet filter, and JSON-LD detail reader for Rossmann Türkiye.",
        access_method="structured_html",
        supports_categories=list(DEFAULT_CATEGORY_PATHS.keys()) + ["*"],
        supports_keyword_search=False,
        requires_credentials=False,
        default_config={
            "min_interval": 2.5,
            "max_pages": 1,
            "detail_limit": 5,
            "category_paths": DEFAULT_CATEGORY_PATHS,
        },
    )

    def allowed_hosts(self, source: SourceConfigRecord) -> set[str]:
        host = (urlparse(source.base_url).hostname or "www.rossmann.com.tr").lower()
        return {host, "www.rossmann.com.tr", "rossmann.com.tr"}

    def credentials_status(self, source: SourceConfigRecord) -> tuple[bool, str | None]:
        return True, None

    def plan_step(
        self,
        source: SourceConfigRecord,
        brief: Brief,
        queries: list[str],
        detail_limit: int,
    ) -> SourcePlanStep | None:
        cfg = source.config or {}
        cat_paths = {**DEFAULT_CATEGORY_PATHS, **(cfg.get("category_paths") or {})}
        path = _resolve_category_path(brief.category, queries, cat_paths)
        if not path:
            return None
        d_limit = max(1, min(int(cfg.get("detail_limit", detail_limit)), 6))
        return SourcePlanStep(
            source_key=source.key,
            adapter=self.meta.key,
            method="category_listing",
            scraping_strategy="site_specific",
            category=brief.category,
            paths=[path],
            queries=queries[:2] or [brief.category],
            filters={
                "budget_try": brief.budget_try,
                "min_budget_try": brief.min_budget_try,
                "requirements": [
                    {"name": r.name, "value": r.value, "required": r.required, "comparison": r.comparison}
                    for r in brief.requirements
                ],
            },
            max_pages=1,
            detail_limit=d_limit,
        )

    async def discover(
        self,
        client: ScrapingHttpClient,
        source: SourceConfigRecord,
        step: SourcePlanStep,
        budget: RequestBudget,
    ) -> tuple[list[RawProductListing], list[str]]:
        cfg = source.config or {}
        min_interval = max(float(cfg.get("min_interval", 2.5)), 2.0)
        hosts = self.allowed_hosts(source)
        base = source.base_url.rstrip("/")
        notes: list[str] = []

        target_path = step.paths[0] if step.paths else "/makyaj"
        url = urljoin(base + "/", target_path.lstrip("/"))
        res = await client.get(url, allowed_hosts=hosts, min_interval=min_interval, budget=budget)
        active_html = res.text
        active_url = res.final_url
        retrieved_at = res.retrieved_at

        # Dynamically discover and apply permitted filters (strictly stripping robots-disallowed dir/categoryId).
        if step.filters.get("requirements") or step.filters.get("budget_try") or step.filters.get("min_budget_try"):
            groups = discover_page_filters(active_html, active_url)
            f_res = apply_discovered_filters(
                step.filters,
                groups,
                active_url,
                strip_disallowed_params=("dir", "categoryId", "product_list_dir"),
            )
            for af in f_res.applied_filters:
                notes.append(f"applied_filter:{af}")
            for uf in f_res.unsupported_filters:
                notes.append(f"unsupported_filter:{uf}")
            if f_res.filtered_url and await client.can_fetch(f_res.filtered_url, allowed_hosts=hosts):
                try:
                    f_page = await client.get(f_res.filtered_url, allowed_hosts=hosts, min_interval=min_interval, budget=budget)
                    active_html = f_page.text
                    active_url = f_page.final_url
                    retrieved_at = f_page.retrieved_at
                except (BudgetExceededError, RobotsDisallowedError, NetworkFetchError, AccessRestrictedError) as exc:
                    notes.append(f"Skipped filtered fetch: {exc}")

        listings = _extract_rossmann_listings(
            active_html,
            page_url=active_url,
            source=source,
            retrieved_at=retrieved_at,
            category_hint=step.category,
        )
        if not listings:
            notes.append("Rossmann category page returned HTTP 200 without extractable products.")
            return [], notes
        if step.detail_limit <= 0:
            return listings, notes

        top = rank_listings_for_brief(listings, step.filters.get("budget_try"), None, step.queries, step.detail_limit)
        by_url = {item.url: item for item in listings}
        for item in top:
            if not item.url or item.url == item.page_url:
                continue
            try:
                d_res = await client.get(item.url, allowed_hosts=hosts, min_interval=min_interval, budget=budget)
            except (BudgetExceededError, RobotsDisallowedError) as exc:
                notes.append(f"Stopped detail fetches: {exc}")
                break
            except NetworkFetchError as exc:
                notes.append(f"Skipped detail page ({item.url}): {exc}")
                continue
            except AccessRestrictedError:
                notes.append("Detail page returned access restriction; keeping listing results.")
                break
            detail = listing_from_product_jsonld(
                extract_jsonld_objects(d_res.text),
                source_key=source.key,
                source_name=source.name,
                page_url=d_res.final_url,
                retrieved_at=d_res.retrieved_at,
                aggregator=False,
            )
            if detail:
                extra = extract_html_table_specs(d_res.text)
                if detail.description:
                    extra.extend(extract_key_value_text_specs(detail.description))
                seen_sp = {(s.label.casefold(), s.value.casefold()) for s in detail.specs}
                for sp in extra:
                    if (sp.label.casefold(), sp.value.casefold()) not in seen_sp:
                        seen_sp.add((sp.label.casefold(), sp.value.casefold()))
                        detail.specs.append(sp)
                if not detail.offers and item.offers:
                    detail.offers = list(item.offers)
                if not detail.category_hint:
                    detail.category_hint = step.category
                if not detail.availability and detail.offers and detail.offers[0].availability:
                    detail.availability = detail.offers[0].availability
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
        res = await client.get(product_url, allowed_hosts=self.allowed_hosts(source), min_interval=max(float(cfg.get("min_interval", 2.5)), 2.0), budget=budget)
        detail = listing_from_product_jsonld(
            extract_jsonld_objects(res.text),
            source_key=source.key,
            source_name=source.name,
            page_url=res.final_url,
            retrieved_at=res.retrieved_at,
            aggregator=False,
        )
        if detail and detail.description:
            detail.specs.extend(extract_key_value_text_specs(detail.description))
        return detail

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
        cfg = source.config or {}
        cat_paths = {**DEFAULT_CATEGORY_PATHS, **(cfg.get("category_paths") or {})}
        path = _resolve_category_path(category, [query or ""], cat_paths) or "/makyaj/fondoten"
        base = source.base_url.rstrip("/")
        target = urljoin(base + "/", path.lstrip("/"))
        res = await client.get(target, allowed_hosts=self.allowed_hosts(source), min_interval=max(float(cfg.get("min_interval", 2.5)), 2.0), budget=RequestBudget(2), use_cache=False)
        found = _extract_rossmann_listings(res.text, page_url=res.final_url, source=source, retrieved_at=res.retrieved_at, category_hint=category)
        return {
            "ok": len(found) > 0,
            "status": "operational" if found else "error",
            "robots_allowed": True,
            "tested_category_override": override,
            "url": res.final_url,
            "http_status": res.status,
            "listings_found": len(found),
            "sample_products": [
                {"name": x.name, "brand": x.brand, "price": min((o.price for o in x.offers if o.price), default=None), "url": x.url, "specs_count": len(x.specs)}
                for x in found[:5]
            ],
            "error": None if found else "Category page returned HTTP 200 without extractable products.",
        }
