"""Site-Specific Web Scraping Adapter (Strategy B).

Workflow:
1. Discover or use the website's search endpoint and query ONLY the clean general product name
   (never embedding feature keywords or budget constraints into the search box query).
2. Load the initial search results page.
3. Dynamically inspect the page HTML/JSON to discover actual filter controls
   (checkboxes, dropdowns, sliders, price ranges, and facet links).
4. Map the user's brief constraints/features onto discovered controls, apply the matched
   filters, and fetch the filtered results page without ever inventing unsupported filters.
5. Extract listings and detail specs; report any unsupported filters honestly for downstream evaluation.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urljoin, urlparse

from ...research_models import Brief, Requirement
from ..filters import build_search_url_from_discovery, discover_page_filters, match_and_apply_filters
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


def _extract_listings_from_html(
    html_text: str,
    *,
    source: SourceConfigRecord,
    page_url: str,
    retrieved_at: Any,
    aggregator: bool,
) -> list[RawProductListing]:
    objs = extract_jsonld_objects(html_text)
    found = listings_from_itemlist(
        objs,
        source_key=source.key,
        source_name=source.name,
        page_url=page_url,
        retrieved_at=retrieved_at,
        aggregator=aggregator,
    )
    if not found:
        single = listing_from_product_jsonld(
            objs,
            source_key=source.key,
            source_name=source.name,
            page_url=page_url,
            retrieved_at=retrieved_at,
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
                page_url=page_url,
                image_url=c.get("image_url"),
                offers=[RawOffer(price=c["price"], currency="TRY", url=c["url"])] if c.get("price") else [],
                retrieved_at=retrieved_at,
                detail_level="listing",
                aggregator=aggregator,
            )
            for c in extract_product_cards(html_text, page_url)
        ]
    return found


def _brief_from_step(step: SourcePlanStep) -> Brief:
    f = step.filters or {}
    reqs: list[Requirement] = []
    for raw_r in f.get("requirements") or []:
        if isinstance(raw_r, Requirement):
            reqs.append(raw_r)
        elif isinstance(raw_r, dict):
            try:
                reqs.append(Requirement.model_validate(raw_r))
            except Exception:
                continue
    return Brief(
        category=step.category or "other",
        min_budget_try=f.get("min_budget_try"),
        budget_try=f.get("budget_try"),
        min_screen_inches=f.get("min_screen_inches"),
        preferences=list(f.get("preferences") or []),
        requirements=reqs,
    )


class SiteSpecificFilterAdapter:
    meta = AdapterMetadata(
        key="site_specific",
        name="Site-Specific Dynamic Filter Adapter",
        description=(
            "Searches only the clean product name, dynamically discovers filter controls on search results pages, "
            "applies supported filters, and preserves unsupported constraints for downstream evaluation."
        ),
        access_method="structured_html",
        default_strategy="site_specific",
        supports_categories=["*"],
        supports_keyword_search=True,
        requires_credentials=False,
        default_config={
            "min_interval": 3.0,
            "detail_limit": 4,
            "aggregator": False,
            "search_url_template": "",
            "category_paths": {},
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
        d_limit = max(1, min(int(cfg.get("detail_limit", detail_limit)), 6))
        filter_payload = {
            "min_budget_try": brief.min_budget_try,
            "budget_try": brief.budget_try,
            "min_screen_inches": brief.min_screen_inches,
            "preferences": list(brief.preferences),
            "requirements": [r.model_dump(mode="json") for r in brief.requirements],
        }
        return SourcePlanStep(
            source_key=source.key,
            adapter=self.meta.key,
            method="keyword_search",
            scraping_strategy="site_specific",
            category=brief.category,
            queries=queries[:1] or [brief.category],
            filters=filter_payload,
            max_pages=2,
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
        clean_query = (step.queries[0] if step.queries else step.category).strip() or "product"
        notes: list[str] = ["strategy:site_specific", f"search_query:{clean_query}"]

        tmpl = str(cfg.get("search_url_template") or "").strip()
        home_html: str | None = None
        if not tmpl or "{query}" not in tmpl:
            home_res = await client.get(base + "/", allowed_hosts=hosts, min_interval=min_interval, budget=budget)
            home_html = home_res.text

        search_url = build_search_url_from_discovery(base, home_html, clean_query, tmpl)
        search_res = await client.get(search_url, allowed_hosts=hosts, min_interval=min_interval, budget=budget)

        # Dynamically inspect filter controls on the loaded search results page
        groups = discover_page_filters(search_res.text, search_res.final_url)
        notes.append(f"discovered_filter_groups:{len(groups)}")

        brief = _brief_from_step(step)
        filter_plan = match_and_apply_filters(brief, groups, search_res.final_url)

        for af in filter_plan.applied_filters:
            notes.append(f"applied_filter:{af.filter_group}={af.applied_label}({af.query_param}={af.applied_value})")
        for uf in filter_plan.unsupported_requirements:
            notes.append(f"unsupported_filter:{uf}")

        active_html = search_res.text
        active_url = search_res.final_url
        active_ts = search_res.retrieved_at

        if filter_plan.filtered_url and filter_plan.filtered_url != search_res.final_url:
            # Strict strategy guarantee: if filtered navigation fails (robots/network/restricted), fail explicitly — never fall back silently
            filtered_res = await client.get(
                filter_plan.filtered_url,
                allowed_hosts=hosts,
                min_interval=min_interval,
                budget=budget,
            )
            active_html = filtered_res.text
            active_url = filtered_res.final_url
            active_ts = filtered_res.retrieved_at

        listings = _extract_listings_from_html(
            active_html,
            source=source,
            page_url=active_url,
            retrieved_at=active_ts,
            aggregator=aggregator,
        )
        if not listings:
            notes.append("No structured products extracted from site-specific results.")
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
            merged = detail or item.model_copy(
                update={"detail_level": "detail", "page_url": d_res.final_url, "retrieved_at": d_res.retrieved_at}
            )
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
        step = self.plan_step(source, Brief(category=clean_cat), [query or clean_cat], detail_limit=0)
        assert step is not None
        step = step.model_copy(update={"detail_limit": 0})
        listings, notes = await self.discover(client, source, step, RequestBudget(4))
        return {
            "ok": len(listings) > 0,
            "status": "operational" if listings else "error",
            "robots_allowed": True,
            "listings_found": len(listings),
            "sample_products": [
                {
                    "name": x.name,
                    "brand": x.brand,
                    "price": min((o.price for o in x.offers if o.price), default=None),
                    "url": x.url,
                    "specs_count": len(x.specs),
                }
                for x in listings[:5]
            ],
            "notes": notes,
            "error": None if listings else ("; ".join(notes) or "No listings extracted."),
        }
