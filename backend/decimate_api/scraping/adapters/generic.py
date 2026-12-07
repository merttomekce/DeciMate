"""Generic configurable structured-data adapter for admin-added website sources."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote_plus, urljoin, urlparse

from ...research_models import Brief
from ..filters import build_search_url_from_discovery, discover_search_form
from ..html_parse import extract_jsonld_objects, extract_product_cards
from ..http import AccessRestrictedError, BudgetExceededError, NetworkFetchError, RequestBudget, RobotsDisallowedError, ScrapingHttpClient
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


class GenericAdapter:
    meta = AdapterMetadata(
        key="generic",
        name="General Web Scraping Adapter",
        description="Robots-compliant general adapter: discovers site search or category URLs, searches clean product terms without filter interaction.",
        access_method="structured_html",
        default_strategy="general",
        supports_categories=["*"],
        supports_keyword_search=True,
        requires_credentials=False,
        default_config={
            "min_interval": 3.0,
            "detail_limit": 4,
            "aggregator": False,
            "category_paths": {},
            "search_url_template": "",
        },
    )

    def allowed_hosts(self, source: SourceConfigRecord) -> set[str]:
        host = (urlparse(source.base_url).hostname or "").lower()
        return {host} if host else set()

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
        cat_paths = cfg.get("category_paths") or {}
        d_limit = max(1, min(int(cfg.get("detail_limit", detail_limit)), 6))
        # General scraping uses clean product search only and never applies website filters
        clean_queries = queries[:2] or [brief.category]
        if isinstance(cat_paths, dict) and cat_paths.get(brief.category):
            return SourcePlanStep(
                source_key=source.key,
                adapter=self.meta.key,
                method="category_listing",
                scraping_strategy="general",
                category=brief.category,
                paths=[str(cat_paths[brief.category])],
                queries=clean_queries,
                filters={},
                detail_limit=d_limit,
            )
        return SourcePlanStep(
            source_key=source.key,
            adapter=self.meta.key,
            method="keyword_search",
            scraping_strategy="general",
            category=brief.category,
            paths=["/"],
            queries=clean_queries,
            filters={},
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
        min_interval = max(float(cfg.get("min_interval", 3.0)), 2.5)
        aggregator = bool(cfg.get("aggregator", False))
        hosts = self.allowed_hosts(source)
        base = source.base_url.rstrip("/")
        notes: list[str] = ["strategy:general"]
        first_query = (step.queries[0] if step.queries else step.category).strip() or "product"

        prefetched_results: list[Any] = []
        if step.method == "keyword_search":
            tmpl = str(cfg.get("search_url_template") or "").strip()
            if tmpl and "{query}" in tmpl:
                urls = [urljoin(base + "/", tmpl.replace("{query}", quote_plus(q)).lstrip("/")) for q in step.queries[:2]]
            else:
                home_res = await client.get(base + "/", allowed_hosts=hosts, min_interval=min_interval, budget=budget)
                if discover_search_form(home_res.text, home_res.final_url) is not None:
                    discovered_url = build_search_url_from_discovery(base, home_res.text, first_query, None)
                    notes.append(f"search_query:{first_query}")
                    urls = [discovered_url]
                else:
                    # Site has no search form (static listing page like custom catalog fixture): reuse homepage HTML
                    prefetched_results.append(home_res)
                    urls = []
        else:
            urls = [p if p.startswith("http") else urljoin(base + "/", p.lstrip("/")) for p in step.paths]

        listings: list[RawProductListing] = []
        seen: set[str] = set()
        pages = [*prefetched_results]
        for url in urls:
            pages.append(await client.get(url, allowed_hosts=hosts, min_interval=min_interval, budget=budget))

        for res in pages:
            objs = extract_jsonld_objects(res.text)
            found = listings_from_itemlist(
                objs,
                source_key=source.key,
                source_name=source.name,
                page_url=res.final_url,
                retrieved_at=res.retrieved_at,
                aggregator=aggregator,
            )
            if not found:
                single = listing_from_product_jsonld(
                    objs,
                    source_key=source.key,
                    source_name=source.name,
                    page_url=res.final_url,
                    retrieved_at=res.retrieved_at,
                    aggregator=aggregator,
                )
                if single:
                    found = [single]
            if not found:
                found = [
                    RawProductListing(
                        source_key=source.key,
                        source_name=source.name,
                        name=c["name"],
                        url=c["url"],
                        page_url=res.final_url,
                        image_url=c.get("image_url"),
                        offers=[RawOffer(price=c["price"], currency="TRY", url=c["url"])] if c.get("price") else [],
                        retrieved_at=res.retrieved_at,
                        detail_level="listing",
                        aggregator=aggregator,
                    )
                    for c in extract_product_cards(res.text, res.final_url)
                ]
            for item in found:
                if item.url not in seen:
                    seen.add(item.url)
                    listings.append(item)

        if not listings:
            notes.append("No structured products extracted.")
            return [], notes

        top = rank_listings_for_brief(
            listings,
            step.filters.get("budget_try"),
            step.filters.get("min_screen_inches"),
            step.queries,
            step.detail_limit,
        )
        by_url = {item.url: item for item in listings}
        for item in top:
            if item.detail_level == "detail" or not item.url or item.url == item.page_url:
                continue
            if (urlparse(item.url).hostname or "").lower() not in hosts:
                continue
            try:
                d_res = await client.get(item.url, allowed_hosts=hosts, min_interval=min_interval, budget=budget)
            except (BudgetExceededError, RobotsDisallowedError):
                break
            except NetworkFetchError:
                continue
            except AccessRestrictedError:
                raise
            d_objs = extract_jsonld_objects(d_res.text)
            detail = listing_from_product_jsonld(
                d_objs,
                source_key=source.key,
                source_name=source.name,
                page_url=d_res.final_url,
                retrieved_at=d_res.retrieved_at,
                aggregator=aggregator,
            )
            extra = extract_html_table_specs(d_res.text)
            if detail and detail.description:
                extra.extend(extract_key_value_text_specs(detail.description))
            merged = detail or item.model_copy(update={"detail_level": "detail", "page_url": d_res.final_url, "retrieved_at": d_res.retrieved_at})
            merged_specs: list[RawSpec] = []
            seen_sp: set[tuple[str, str]] = set()
            for sp in [*merged.specs, *item.specs, *extra]:
                sig = (sp.label.casefold(), sp.value.casefold())
                if sig not in seen_sp:
                    seen_sp.add(sig)
                    merged_specs.append(sp)
            if not merged.offers and item.offers:
                merged.offers = list(item.offers)
            if not merged.image_url and item.image_url:
                merged.image_url = item.image_url
            merged.specs = merged_specs
            by_url[item.url] = merged

        return list(by_url.values()), notes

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
        detail = listing_from_product_jsonld(
            extract_jsonld_objects(res.text),
            source_key=source.key,
            source_name=source.name,
            page_url=res.final_url,
            retrieved_at=res.retrieved_at,
            aggregator=bool(cfg.get("aggregator", False)),
        )
        if detail:
            detail.specs.extend(extract_html_table_specs(res.text))
        return detail

    async def test_connection(
        self,
        client: ScrapingHttpClient,
        source: SourceConfigRecord,
        category: str = "television",
        query: str | None = None,
    ) -> dict[str, Any]:
        clean_cat = (category or "product").strip() or "product"
        brief = Brief(category=clean_cat)
        step = self.plan_step(source, brief, [query or clean_cat], detail_limit=0)
        if step is None:
            return {"ok": False, "status": "error", "error": "Missing category_paths or search_url_template."}
        step = step.model_copy(update={"detail_limit": 0})
        listings, notes = await self.discover(client, source, step, RequestBudget(3))
        return {
            "ok": len(listings) > 0,
            "status": "operational" if listings else "error",
            "robots_allowed": True,
            "listings_found": len(listings),
            "sample_products": [
                {"name": x.name, "brand": x.brand, "price": min((o.price for o in x.offers if o.price), default=None), "url": x.url, "specs_count": len(x.specs)}
                for x in listings[:5]
            ],
            "error": None if listings else ("; ".join(notes) or "No listings extracted."),
        }
