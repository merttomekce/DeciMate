"""Akakce website adapter (robots-compliant category listing + JSON-LD + polite detail spec/offer extraction)."""

from __future__ import annotations

import asyncio
import html as html_lib
import re
from typing import Any
from urllib.parse import quote_plus, urljoin, urlparse

from ...research_models import Brief
from ..html_parse import extract_jsonld_objects, extract_product_cards
from ..http import AccessRestrictedError, BudgetExceededError, NetworkFetchError, RequestBudget, RobotsDisallowedError, ScrapingHttpClient
from ..models import RawOffer, RawProductListing, RawSpec, SourcePlanStep
from ..redirects import resolve_offer_redirect
from .base import (
    AdapterMetadata,
    FEATURE_KEYWORD_RULES,
    SourceConfigRecord,
    extract_html_table_specs,
    extract_key_value_text_specs,
    listing_from_product_jsonld,
    listings_from_itemlist,
    rank_listings_for_brief,
)

DEFAULT_CATEGORY_PATHS: dict[str, str] = {
    "television": "/televizyon.html",
    "laptop": "/laptop-notebook.html",
    "smartphone": "/cep-telefonu.html",
    "headphones": "/bluetooth-kulaklik.html",
    "monitor": "/monitor.html",
}

_DESCRIPTIVE_TEXT_RE = re.compile(
    r'["\']descriptiveText["\']\s*:\s*\[\s*\d+\s*,\s*"((?:[^"\\]|\\.)*)"\s*\]',
    re.S,
)


def _extract_akakce_descriptive_specs(raw_html: str) -> list[RawSpec]:
    unescaped = html_lib.unescape(raw_html)
    out: list[RawSpec] = []
    seen: set[tuple[str, str]] = set()
    hdr_found: list[str] = []

    def _add(lbl: str, val: str, origin: str = "description_text") -> None:
        l = re.sub(r"\s+", " ", lbl).strip(" :-")
        v = re.sub(r"\s+", " ", val).strip(" :-")
        if 1 < len(l) <= 60 and 0 < len(v) <= 140 and (l.casefold(), v.casefold()) not in seen:
            seen.add((l.casefold(), v.casefold()))
            out.append(RawSpec(label=l, value=v, origin="description_text" if origin == "description_text" else "structured"))

    for m in _DESCRIPTIVE_TEXT_RE.finditer(unescaped):
        text = m.group(1).replace('\\"', '"').replace("\\/", "/")
        for part in text.split(","):
            seg = part.strip()
            if not seg:
                continue
            if ":" in seg:
                k, _, v = seg.partition(":")
                if k.strip() and v.strip():
                    _add(k, v)
                continue
            if seg.upper() in ("HDR10", "HDR10+", "HLG", "HDR", "DOLBY VISION"):
                hdr_found.append(seg)
            for key, pat in FEATURE_KEYWORD_RULES:
                if pat.search(seg):
                    _add(key, "Yes")
        if hdr_found:
            _add("HDR formats", ", ".join(dict.fromkeys(hdr_found)))

    if not out:
        out.extend(extract_html_table_specs(raw_html))
    return out


def _cards_to_listings(raw_html: str, *, page_url: str, source_key: str, source_name: str, retrieved_at: Any) -> list[RawProductListing]:
    out: list[RawProductListing] = []
    for c in extract_product_cards(raw_html, page_url):
        offers = [RawOffer(price=c["price"], currency="TRY", url=c["url"])] if c.get("price") else []
        out.append(
            RawProductListing(
                source_key=source_key,
                source_name=source_name,
                name=c["name"],
                url=c["url"],
                page_url=page_url,
                image_url=c.get("image_url"),
                offers=offers,
                retrieved_at=retrieved_at,
                detail_level="listing",
                aggregator=True,
            )
        )
    return out


class AkakceAdapter:
    meta = AdapterMetadata(
        key="akakce",
        name="Akakçe Structured Catalog",
        description="Reads robots-permitted Akakçe category pages and detail JSON-LD/spec metadata.",
        access_method="structured_html",
        supports_categories=["*"],
        supports_keyword_search=True,
        requires_credentials=False,
        default_config={
            "min_interval": 1.5,
            "max_pages": 2,
            "max_products": 32,
            "detail_limit": 10,
            "category_paths": DEFAULT_CATEGORY_PATHS,
        },
    )

    def allowed_hosts(self, source: SourceConfigRecord) -> set[str]:
        host = (urlparse(source.base_url).hostname or "www.akakce.com").lower()
        return {host, "www.akakce.com", "akakce.com"}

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
        max_pages = max(1, min(int(cfg.get("max_pages", 2)), 3))
        d_limit = max(1, min(int(cfg.get("detail_limit", max(detail_limit, 10))), 16))
        max_products = max(10, min(int(cfg.get("max_products", 32)), 60))
        filters: dict[str, Any] = {"budget_try": brief.budget_try, "min_screen_inches": brief.min_screen_inches}
        brand_val = next(
            (req.value.strip() for req in brief.requirements if req.name.strip().casefold() == "brand" and req.value.strip()),
            None,
        )
        if brief.requirements:
            filters["requirements"] = [
                {
                    "name": req.name,
                    "value": req.value,
                    "required": req.required,
                    "comparison": req.comparison,
                }
                for req in brief.requirements
            ]
        base_queries = queries[:2] or [brief.category]
        if brand_val:
            primary = base_queries[0]
            branded_q = primary if brand_val.casefold() in primary.casefold() else f"{brand_val} {primary}"
            kw_queries = [branded_q]
            if primary.casefold() != branded_q.casefold():
                kw_queries.append(primary)
            return SourcePlanStep(
                source_key=source.key,
                adapter=self.meta.key,
                method="keyword_search",
                category=brief.category,
                queries=kw_queries[:2],
                filters=filters,
                max_pages=1,
                max_products=max_products,
                detail_limit=d_limit,
            )
        path = cat_paths.get(brief.category)
        if path:
            paths = [path]
            if max_pages >= 2 and path.endswith(".html"):
                paths.append(path[:-5] + ",2.html")
            if max_pages >= 3 and path.endswith(".html"):
                paths.append(path[:-5] + ",3.html")
            return SourcePlanStep(
                source_key=source.key,
                adapter=self.meta.key,
                method="category_listing",
                category=brief.category,
                paths=paths,
                queries=base_queries,
                filters=filters,
                max_pages=max_pages,
                max_products=max_products,
                detail_limit=d_limit,
            )
        return SourcePlanStep(
            source_key=source.key,
            adapter=self.meta.key,
            method="keyword_search",
            category=brief.category,
            queries=base_queries,
            filters=filters,
            max_pages=max_pages,
            max_products=max_products,
            detail_limit=d_limit,
        )

    def _merge_detail(self, item: RawProductListing, raw_html: str, final_url: str, retrieved_at: Any, source: SourceConfigRecord) -> RawProductListing:
        objs = extract_jsonld_objects(raw_html)
        detail = listing_from_product_jsonld(
            objs,
            source_key=source.key,
            source_name=source.name,
            page_url=final_url,
            retrieved_at=retrieved_at,
            aggregator=True,
        )
        desc_specs = _extract_akakce_descriptive_specs(raw_html)
        if detail and detail.description:
            desc_specs.extend(extract_key_value_text_specs(detail.description))

        merged = detail or item.model_copy(update={"page_url": final_url, "retrieved_at": retrieved_at})
        merged_specs: list[RawSpec] = []
        seen_sp: set[tuple[str, str]] = set()
        for sp in [*merged.specs, *item.specs, *desc_specs]:
            sig = (sp.label.casefold(), sp.value.casefold())
            if sig not in seen_sp:
                seen_sp.add(sig)
                merged_specs.append(sp)
        if not merged.offers and item.offers:
            merged.offers = list(item.offers)
        if not merged.image_url and item.image_url:
            merged.image_url = item.image_url
        merged.specs = merged_specs
        return merged

    async def discover(
        self,
        client: ScrapingHttpClient,
        source: SourceConfigRecord,
        step: SourcePlanStep,
        budget: RequestBudget,
    ) -> tuple[list[RawProductListing], list[str]]:
        cfg = source.config or {}
        min_interval = max(float(cfg.get("min_interval", 1.5)), 1.2)
        hosts = self.allowed_hosts(source)
        base = source.base_url.rstrip("/")
        notes: list[str] = []

        if step.method == "category_listing":
            urls = [urljoin(base + "/", p.lstrip("/")) for p in step.paths]
        else:
            urls = []
            for q in step.queries[:2]:
                urls.append(f"{base}/arama/?q={quote_plus(q)}")
                if step.max_pages >= 2:
                    urls.append(f"{base}/arama/?q={quote_plus(q)}&p=2")

        listings: list[RawProductListing] = []
        seen_urls: set[str] = set()
        for page_idx, url in enumerate(urls[: step.max_pages]):
            if len(listings) >= step.max_products * 2:
                break
            try:
                res = await client.get(url, allowed_hosts=hosts, min_interval=min_interval, budget=budget)
            except (BudgetExceededError, RobotsDisallowedError, NetworkFetchError, AccessRestrictedError) as exc:
                if page_idx == 0:
                    raise
                notes.append(f"Skipped page {page_idx + 1} ({url}): {exc}")
                break
            objs = extract_jsonld_objects(res.text)
            ld_found = listings_from_itemlist(
                objs,
                source_key=source.key,
                source_name=source.name,
                page_url=res.final_url,
                retrieved_at=res.retrieved_at,
                aggregator=True,
            )
            card_found = _cards_to_listings(
                res.text,
                page_url=res.final_url,
                source_key=source.key,
                source_name=source.name,
                retrieved_at=res.retrieved_at,
            )
            for item in (*ld_found, *card_found):
                if item.url not in seen_urls:
                    seen_urls.add(item.url)
                    listings.append(item)

        if not listings:
            notes.append("No structured product listings matched on page.")
            return [], notes

        top = rank_listings_for_brief(
            listings,
            step.filters.get("budget_try"),
            step.filters.get("min_screen_inches"),
            step.queries,
            step.detail_limit,
        )
        by_url = {item.url: item for item in listings}
        enriched_urls: set[str] = set()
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
                raise
            merged_item = self._merge_detail(item, d_res.text, d_res.final_url, d_res.retrieved_at, source)
            # Validate/resolve direct retailer URLs concurrently (0 HTTP requests when already direct)
            sem = asyncio.Semaphore(4)

            async def _resolve_one(off: RawOffer) -> None:
                if not off.url:
                    return
                async with sem:
                    off.original_url = off.original_url or off.url
                    rr = await resolve_offer_redirect(client, off.url, expected_seller=off.seller, min_interval=0.5, budget=budget)
                    if rr.verified and rr.resolved_url:
                        off.url = rr.resolved_url
                        off.redirect_type = rr.redirect_type
                    elif rr.redirect_type != "direct":
                        off.url = None
                        off.redirect_type = rr.redirect_type

            await asyncio.gather(*(_resolve_one(off) for off in merged_item.offers[:6]))
            by_url[item.url] = merged_item
            enriched_urls.add(item.url)
        enriched = [by_url[u] for u in enriched_urls]
        return enriched + [it for u, it in by_url.items() if u not in enriched_urls], notes

    async def enrich_url(
        self,
        client: ScrapingHttpClient,
        source: SourceConfigRecord,
        product_url: str,
        budget: RequestBudget,
    ) -> RawProductListing | None:
        cfg = source.config or {}
        min_interval = max(float(cfg.get("min_interval", 3.0)), 2.5)
        res = await client.get(product_url, allowed_hosts=self.allowed_hosts(source), min_interval=min_interval, budget=budget)
        placeholder = RawProductListing(
            source_key=source.key,
            source_name=source.name,
            name="Product",
            url=res.final_url,
            page_url=res.final_url,
            retrieved_at=res.retrieved_at,
            aggregator=True,
        )
        merged = self._merge_detail(placeholder, res.text, res.final_url, res.retrieved_at, source)
        if merged.name == "Product" and not merged.specs and not merged.offers:
            return None
        for off in merged.offers[:6]:
            if off.url:
                off.original_url = off.original_url or off.url
                rr = await resolve_offer_redirect(client, off.url, expected_seller=off.seller, min_interval=0.6, budget=budget)
                if rr.verified and rr.resolved_url:
                    off.url = rr.resolved_url
                    off.redirect_type = rr.redirect_type
                elif rr.redirect_type != "direct":
                    off.url = None
                    off.redirect_type = rr.redirect_type
        return merged

    async def test_connection(
        self,
        client: ScrapingHttpClient,
        source: SourceConfigRecord,
        category: str = "television",
        query: str | None = None,
    ) -> dict[str, Any]:
        cfg = source.config or {}
        cat_paths = {**DEFAULT_CATEGORY_PATHS, **(cfg.get("category_paths") or {})}
        base = source.base_url.rstrip("/")
        path = cat_paths.get(category)
        target = urljoin(base + "/", path.lstrip("/")) if path else f"{base}/arama/?q={quote_plus(query or category)}"
        res = await client.get(
            target,
            allowed_hosts=self.allowed_hosts(source),
            min_interval=max(float(cfg.get("min_interval", 3.0)), 2.5),
            budget=RequestBudget(2),
            use_cache=False,
        )
        objs = extract_jsonld_objects(res.text)
        found = listings_from_itemlist(
            objs,
            source_key=source.key,
            source_name=source.name,
            page_url=res.final_url,
            retrieved_at=res.retrieved_at,
            aggregator=True,
        ) or _cards_to_listings(
            res.text,
            page_url=res.final_url,
            source_key=source.key,
            source_name=source.name,
            retrieved_at=res.retrieved_at,
        )
        return {
            "ok": len(found) > 0,
            "status": "operational" if found else "error",
            "robots_allowed": True,
            "url": res.final_url,
            "http_status": res.status,
            "listings_found": len(found),
            "sample_products": [
                {
                    "name": x.name,
                    "brand": x.brand,
                    "price": min((o.price for o in x.offers if o.price), default=None),
                    "url": x.url,
                    "specs_count": len(x.specs),
                }
                for x in found[:5]
            ],
            "error": None if found else "Page responded HTTP 200 but yielded no product listings.",
        }
