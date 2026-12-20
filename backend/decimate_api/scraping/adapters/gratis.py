"""Gratis Türkiye site-specific cosmetics adapter (www.gratis.com).

Compliance notes:
* gratis.com/robots.txt allows '/' and category/brand/product pages (...-c-<id>, ...-b-<id>, ...-p-<id>),
  while disallowing /search, /search/*, *?query=*, *?brand=*, *?priceRange=*, and *?finish=*.
* Therefore GratisAdapter NEVER calls /search or disallowed filter query parameters. It navigates
  permitted category pages (plus dynamic category/brand link discovery from '/') and enriches
  product detail pages (...-p-<id>) via schema.org Product JSON-LD.
"""

from __future__ import annotations

import html as html_lib
import re
from typing import Any
from urllib.parse import urljoin, urlparse

from ...budget_intent import normalized
from ...research_models import Brief
from ..html_parse import extract_jsonld_objects, extract_product_cards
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
    "makeup": "/makyaj-c-501",
    "makyaj": "/makyaj-c-501",
    "foundation": "/makyaj/fondoten-c-5010304",
    "fondöten": "/makyaj/fondoten-c-5010304",
    "concealer": "/makyaj/kapatici-concealer-c-5010306",
    "kapatıcı": "/makyaj/kapatici-concealer-c-5010306",
    "mascara": "/makyaj/maskara-c-5010201",
    "maskara": "/makyaj/maskara-c-5010201",
    "lipstick": "/makyaj/ruj-c-5010101",
    "ruj": "/makyaj/ruj-c-5010101",
    "liquid lipstick": "/makyaj/likit-ruj-c-5010102",
    "likit ruj": "/makyaj/likit-ruj-c-5010102",
    "blush": "/makyaj/allik-c-5010302",
    "allık": "/makyaj/allik-c-5010302",
    "powder": "/makyaj/pudra-c-5010308",
    "pudra": "/makyaj/pudra-c-5010308",
    "skincare": "/cilt-bakim-c-502",
    "cilt bakımı": "/cilt-bakim-c-502",
    "skincare moisturizer": "/cilt-bakim/gunluk-nemlendirici-kremler-spreyler-c-5020129",
    "moisturizer": "/cilt-bakim/gunluk-nemlendirici-kremler-spreyler-c-5020129",
    "nemlendirici": "/cilt-bakim/gunluk-nemlendirici-kremler-spreyler-c-5020129",
    "face cream": "/cilt-bakim/yuz-bakim-kremleri-c-5020130",
    "yüz kremi": "/cilt-bakim/yuz-bakim-kremleri-c-5020130",
    "shampoo": "/sac-bakim/sampuanlar-c-50301",
    "şampuan": "/sac-bakim/sampuanlar-c-50301",
    "hair care": "/sac-bakim-c-503",
    "saç bakımı": "/sac-bakim-c-503",
    "personal care": "/kisisel-bakim-c-504",
    "kişisel bakım": "/kisisel-bakim-c-504",
    "perfume": "/parfum-deodorant-c-506",
    "parfüm": "/parfum-deodorant-c-506",
}
_NON_COSMETICS_TEST_CATEGORIES = {
    "television", "laptop", "smartphone", "headphones", "monitor", "keyboard",
    "mechanical keyboard", "gaming keyboard", "mouse", "office chair", "coffee machine", "other", "",
}

_CAT_LINK_RE = re.compile(r'href="(/[^"]*?-c-\d+)"', re.I)
_PROD_LINK_RE = re.compile(r'href="(/[^"]*?-p-(\d+))"', re.I)
_BRAND_LINK_RE = re.compile(r'href="(/[^"]*?-b-\d+)"', re.I)
_ANCHOR_TITLE_RE = re.compile(r'<a[^>]+href="([^"]*?-p-(\d+))"[^>]*>(.*?)</a>', re.I | re.S)
_TAG_RE = re.compile(r"<[^>]+>")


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


def _discover_category_or_brand_link(raw_html: str, category: str, queries: list[str], brand_hint: str | None) -> str | None:
    tokens = [t for t in re.findall(r"[a-z0-9çğıöşü]+", normalized(" ".join([category, *queries]))) if len(t) >= 3]
    if brand_hint:
        b_tok = re.sub(r"[^a-z0-9]", "", normalized(brand_hint))
        if b_tok:
            for m in _BRAND_LINK_RE.finditer(raw_html):
                href = m.group(1)
                if b_tok in re.sub(r"[^a-z0-9]", "", normalized(href)):
                    return href
    best: tuple[int, str] | None = None
    for m in _CAT_LINK_RE.finditer(raw_html):
        href = m.group(1)
        hnorm = normalized(href)
        score = sum(1 for t in tokens if t in hnorm)
        if score > 0 and (best is None or score > best[0]):
            best = (score, href)
    return best[1] if best else None


def _extract_gratis_category_listings(raw_html: str, *, page_url: str, source: SourceConfigRecord, retrieved_at: Any, category_hint: str) -> list[RawProductListing]:
    base = "https://www.gratis.com"
    objs = extract_jsonld_objects(raw_html)
    out = listings_from_itemlist(
        objs,
        source_key=source.key,
        source_name=source.name,
        page_url=page_url,
        retrieved_at=retrieved_at,
        aggregator=False,
    )
    if out:
        return [item.model_copy(update={"category_hint": category_hint}) for item in out]

    # Fallback: schema.org ItemList with URL-only entries or product -p-<id> anchor links
    seen: set[str] = set()
    for obj in objs:
        elems = obj.get("itemListElement")
        if not isinstance(elems, list):
            continue
        for elem in elems:
            if not isinstance(elem, dict):
                continue
            url = elem.get("url") or (elem.get("item", {}).get("url") if isinstance(elem.get("item"), dict) else None)
            if not isinstance(url, str) or "-p-" not in url:
                continue
            abs_url = urljoin(base, url)
            if abs_url in seen:
                continue
            seen.add(abs_url)
            slug = urlparse(abs_url).path.rstrip("/").split("/")[-1]
            slug = re.sub(r"-p-\d+$", "", slug).replace("-", " ").strip().title()
            name = str(elem.get("name") or slug or "Gratis Product").strip()
            pid_m = re.search(r"-p-(\d+)$", urlparse(abs_url).path)
            out.append(
                RawProductListing(
                    source_key=source.key,
                    source_name=source.name,
                    name=name[:240],
                    url=abs_url,
                    page_url=page_url,
                    model_code=pid_m.group(1) if pid_m else None,
                    category_hint=category_hint,
                    retrieved_at=retrieved_at,
                    detail_level="listing",
                    aggregator=False,
                )
            )
    if out:
        return out

    # HTML anchor fallback for -p-<id> URLs
    for m in _ANCHOR_TITLE_RE.finditer(raw_html):
        href, pid, inner = m.group(1), m.group(2), m.group(3)
        abs_url = urljoin(base, href)
        if abs_url in seen:
            continue
        text = " ".join(html_lib.unescape(_TAG_RE.sub(" ", inner)).split())
        if len(text) < 4:
            slug = re.sub(r"-p-\d+$", "", urlparse(abs_url).path.split("/")[-1]).replace("-", " ").title()
            text = slug
        if len(text) >= 4:
            seen.add(abs_url)
            out.append(
                RawProductListing(
                    source_key=source.key,
                    source_name=source.name,
                    name=text[:240],
                    url=abs_url,
                    page_url=page_url,
                    model_code=pid,
                    category_hint=category_hint,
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


class GratisAdapter:
    meta = AdapterMetadata(
        key="gratis",
        name="Gratis Türkiye",
        description="Robots-compliant cosmetics category & JSON-LD detail reader for Gratis (never calls disallowed /search or query filter params).",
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
        host = (urlparse(source.base_url).hostname or "www.gratis.com").lower()
        return {host, "www.gratis.com", "gratis.com"}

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
            # Skip non-cosmetics electronics categories cleanly when no category mapping exists.
            if brief.category in ("television", "laptop", "smartphone", "headphones", "monitor", "keyboard", "mechanical keyboard", "gaming keyboard", "mouse", "office chair", "coffee machine"):
                return None
            path = "/"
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

        # Gratis robots.txt disallows ?brand= / ?finish= / ?priceRange=; record non-brand filters as unsupported.
        # For Brand, Gratis provides permitted /<brand>-b-<id> pages right in its category header navigation!
        brand_hint: str | None = None
        for req in step.filters.get("requirements") or []:
            if isinstance(req, dict):
                rn, rv = str(req.get("name") or ""), str(req.get("value") or "")
                if rn.casefold() in ("brand", "marka") and rv:
                    brand_hint = rv
                elif rn and rv:
                    notes.append(f"unsupported_filter:{rn}={rv}")

        target_path = step.paths[0] if step.paths else "/"
        cat_url = urljoin(base + "/", target_path.lstrip("/"))
        res = await client.get(cat_url, allowed_hosts=hosts, min_interval=min_interval, budget=budget)

        # If starting from '/', dynamically resolve a permitted -c-<id> or -b-<id> page.
        if target_path == "/":
            disc = _discover_category_or_brand_link(res.text, step.category, step.queries, brand_hint)
            if disc:
                d_url = urljoin(base + "/", disc.lstrip("/"))
                if await client.can_fetch(d_url, allowed_hosts=hosts):
                    res = await client.get(d_url, allowed_hosts=hosts, min_interval=min_interval, budget=budget)
                    notes.append(f"Discovered category path: {disc}")

        listings = _extract_gratis_category_listings(
            res.text,
            page_url=res.final_url,
            source=source,
            retrieved_at=res.retrieved_at,
            category_hint=step.category,
        )

        # When a specific Brand is requested (e.g. "Maybelline foundation") and isn't on page 1 of the category,
        # navigate to Gratis's permitted brand page (...-b-<id>) and filter products matching category slug tokens.
        if brand_hint:
            b_norm = re.sub(r"[^a-z0-9]", "", normalized(brand_hint))
            has_brand = any(b_norm and b_norm in re.sub(r"[^a-z0-9]", "", normalized(x.name + " " + (x.brand or ""))) for x in listings)
            if not has_brand:
                brand_link = _discover_category_or_brand_link(res.text, step.category, step.queries, brand_hint)
                if brand_link and "-b-" in brand_link:
                    b_url = urljoin(base + "/", brand_link.lstrip("/"))
                    if await client.can_fetch(b_url, allowed_hosts=hosts):
                        try:
                            b_res = await client.get(b_url, allowed_hosts=hosts, min_interval=min_interval, budget=budget)
                            b_items = _extract_gratis_category_listings(
                                b_res.text,
                                page_url=b_res.final_url,
                                source=source,
                                retrieved_at=b_res.retrieved_at,
                                category_hint=step.category,
                            )
                            cat_tokens = [
                                t for t in re.findall(r"[a-z0-9çğıöşü]+", normalized(" ".join([step.category, *step.queries])))
                                if len(t) >= 3 and t not in b_norm
                            ]
                            matched_b = [
                                x for x in b_items
                                if any(tok in normalized(x.name + " " + urlparse(x.url).path) for tok in cat_tokens)
                            ]
                            if matched_b or b_items:
                                listings = matched_b or b_items
                                notes.append(f"applied_filter:Brand={brand_hint}")
                        except (BudgetExceededError, RobotsDisallowedError, NetworkFetchError, AccessRestrictedError) as exc:
                            notes.append(f"Brand page skipped ({exc}); using category listings.")
                else:
                    notes.append(f"unsupported_filter:Brand={brand_hint}")

        if not listings:
            notes.append("Gratis category page returned HTTP 200 without extractable product items.")
            return [], notes

        if step.detail_limit <= 0:
            return listings, notes

        # Prioritize brand/query matches before enriching detail pages for full schema.org Product JSON-LD.
        rank_terms = list(step.queries)
        if brand_hint:
            rank_terms.append(brand_hint)
        top = rank_listings_for_brief(listings, step.filters.get("budget_try"), None, rank_terms, step.detail_limit)
        enriched_list: list[RawProductListing] = []
        for item in top:
            if not item.url or item.url == item.page_url or "-p-" not in item.url:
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
                notes.append("Detail page returned access restriction; keeping enriched results.")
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
                if not detail.category_hint:
                    detail.category_hint = step.category
                if not detail.availability and detail.offers and detail.offers[0].availability:
                    detail.availability = detail.offers[0].availability
                enriched_list.append(detail)
        # Never pollute DeciMate results with 19 un-enriched price-less URL stubs once detail JSON-LD succeeds.
        if enriched_list:
            return enriched_list, notes
        return listings[: step.detail_limit], notes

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
        path = _resolve_category_path(category, [query or ""], cat_paths) or "/makyaj/fondoten-c-5010304"
        base = source.base_url.rstrip("/")
        target = urljoin(base + "/", path.lstrip("/"))
        res = await client.get(target, allowed_hosts=self.allowed_hosts(source), min_interval=max(float(cfg.get("min_interval", 2.5)), 2.0), budget=RequestBudget(3), use_cache=False)
        found = _extract_gratis_category_listings(res.text, page_url=res.final_url, source=source, retrieved_at=res.retrieved_at, category_hint=category)
        if found and not found[0].offers and "-p-" in found[0].url:
            try:
                enriched = await self.enrich_url(client, source, found[0].url, RequestBudget(2))
                if enriched:
                    found[0] = enriched
            except (BudgetExceededError, RobotsDisallowedError, NetworkFetchError, AccessRestrictedError):
                pass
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
            "error": None if found else "Category page returned HTTP 200 without extractable product items.",
        }
