"""Generic structured-data adapter for admin-added website sources.

Allows admins to configure any new website from the Admin Panel (via ``category_paths``
and/or ``search_url_template`` in ``source.config``) without touching backend code.
Uses PoliteHttpClient + schema.org JSON-LD + HTML spec tables.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote_plus, urljoin, urlparse

from bs4 import BeautifulSoup

from ...config import Settings
from ...db.models import Source
from ..http import AccessBlocked, BudgetExhausted, FetchFailed, PoliteHttpClient, RequestBudget, RobotsBlocked
from ..models import PlanStep, RawListing, RawOffer, RawSpec
from .base import (
    AdapterMeta,
    clean_price,
    extract_html_spec_pairs,
    extract_jsonld_objects,
    extract_key_value_text_specs,
    filter_and_rank_listings,
    listing_from_product_jsonld,
    listings_from_itemlist,
)


def _fallback_cards(raw_html: str, *, base_url: str, page_url: str, source_key: str, source_name: str, retrieved_at: Any, aggregator: bool) -> list[RawListing]:
    soup = BeautifulSoup(raw_html, "html.parser")
    out: list[RawListing] = []
    seen: set[str] = set()
    for card in soup.select("[itemtype*='Product'], article, li[class*='product'], div[class*='product-card']"):
        a = card.select_one("a[href]")
        if not a:
            continue
        abs_u = urljoin(page_url, str(a.get("href") or ""))
        if not abs_u.startswith(("http://", "https://")) or abs_u in seen:
            continue
        h = card.select_one("h1, h2, h3, h4, [itemprop='name']") or a
        name = h.get_text(" ", strip=True)
        if len(name) < 4:
            continue
        price = None
        for p_el in card.select("[itemprop='price'], [class*='price'], [class*='Price']"):
            cand = clean_price(p_el.get("content") or p_el.get_text(" ", strip=True))
            if cand and cand >= 10:
                price = cand
                break
        img_el = card.select_one("img")
        img = urljoin(base_url, str(img_el.get("src"))) if img_el and img_el.get("src") else None
        seen.add(abs_u)
        out.append(
            RawListing(
                source_key=source_key,
                source_name=source_name,
                name=name,
                url=abs_u,
                page_url=page_url,
                image_url=img,
                offers=[RawOffer(price=price, currency="TRY", url=abs_u)] if price else [],
                retrieved_at=retrieved_at,
                detail_level="listing",
                source_type="retailer",
                aggregator=aggregator,
            )
        )
    return out


class GenericStructuredAdapter:
    meta = AdapterMeta(
        key="generic_structured",
        name="Generic Structured Web Adapter",
        description="Configurable robots-compliant adapter reading JSON-LD ItemList/Product and HTML spec tables from admin-added websites.",
        access_method="structured_html",
        supports_categories=["*"],
        supports_keyword_search=True,
        requires_credentials=False,
        default_config={
            "min_interval": 3.0,
            "max_pages": 1,
            "detail_limit": 4,
            "aggregator": False,
            "category_paths": {},
            "search_url_template": "",
        },
    )

    def allowed_hosts(self, source: Source) -> set[str]:
        host = (urlparse(source.base_url).hostname or "").lower()
        return {host} if host else set()

    def credentials_status(self, settings: Settings, source: Source) -> tuple[bool, str | None]:
        return True, None

    def plan_step(
        self,
        source: Source,
        category: str,
        queries: list[str],
        requirements: list[dict[str, Any]],
        detail_limit: int,
    ) -> PlanStep | None:
        cfg = source.config or {}
        cat_paths = cfg.get("category_paths") or {}
        d_limit = max(1, min(int(cfg.get("detail_limit", detail_limit)), 6))
        if isinstance(cat_paths, dict) and cat_paths.get(category):
            return PlanStep(
                source_key=source.key,
                method="category_listing",
                category=category,
                paths=[str(cat_paths[category])],
                queries=queries[:2],
                max_pages=1,
                detail_limit=d_limit,
            )
        tmpl = str(cfg.get("search_url_template") or "").strip()
        if tmpl and "{query}" in tmpl:
            return PlanStep(
                source_key=source.key,
                method="keyword_search",
                category=category,
                queries=queries[:2],
                max_pages=1,
                detail_limit=d_limit,
            )
        if "*" in (source.categories or []) or category in (source.categories or []):
            # Fallback to base URL if neither category_paths nor search template was set
            return PlanStep(
                source_key=source.key,
                method="category_listing",
                category=category,
                paths=["/"],
                queries=queries[:2],
                max_pages=1,
                detail_limit=d_limit,
            )
        return None

    async def discover(
        self,
        client: PoliteHttpClient,
        settings: Settings,
        source: Source,
        step: PlanStep,
        budget: RequestBudget,
    ) -> tuple[list[RawListing], list[str]]:
        cfg = source.config or {}
        min_interval = max(float(cfg.get("min_interval", 3.0)), 2.5)
        aggregator = bool(cfg.get("aggregator", False))
        hosts = self.allowed_hosts(source)
        base = source.base_url.rstrip("/")
        notes: list[str] = []

        urls: list[str] = []
        if step.method == "keyword_search":
            tmpl = str(cfg.get("search_url_template") or "")
            for q in step.queries[:2]:
                target = tmpl.replace("{query}", quote_plus(q))
                urls.append(target if target.startswith("http") else urljoin(base + "/", target.lstrip("/")))
        else:
            urls = [p if p.startswith("http") else urljoin(base + "/", p.lstrip("/")) for p in step.paths]

        listings: list[RawListing] = []
        seen: set[str] = set()
        for url in urls:
            res = await client.get(url, allowed_hosts=hosts, min_interval=min_interval, budget=budget)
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
                found = _fallback_cards(
                    res.text,
                    base_url=base,
                    page_url=res.final_url,
                    source_key=source.key,
                    source_name=source.name,
                    retrieved_at=res.retrieved_at,
                    aggregator=aggregator,
                )
            for item in found:
                if item.url not in seen:
                    seen.add(item.url)
                    listings.append(item)

        if not listings:
            notes.append("No structured products extracted from page.")
            return [], notes

        reqs_meta = step.filters.get("requirements", []) if isinstance(step.filters, dict) else []
        top = filter_and_rank_listings(listings, reqs_meta, step.queries, step.detail_limit)
        by_url = {l.url: l for l in listings}
        for item in top:
            if item.detail_level == "detail" or not item.url or item.url == item.page_url:
                continue
            item_host = (urlparse(item.url).hostname or "").lower()
            if item_host not in hosts:
                continue
            try:
                d_res = await client.get(item.url, allowed_hosts=hosts, min_interval=min_interval, budget=budget)
            except (BudgetExhausted, RobotsBlocked) as exc:
                notes.append(str(exc))
                break
            except FetchFailed:
                continue
            except AccessBlocked:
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
            extra_specs = extract_html_spec_pairs(d_res.text)
            if detail and detail.description:
                extra_specs.extend(extract_key_value_text_specs(detail.description))
            merged = detail or item.model_copy(update={"detail_level": "detail", "page_url": d_res.final_url, "retrieved_at": d_res.retrieved_at})
            merged_specs: list[RawSpec] = []
            seen_sp: set[tuple[str, str]] = set()
            for sp in [*merged.specs, *item.specs, *extra_specs]:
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

    async def test_connection(
        self,
        client: PoliteHttpClient,
        settings: Settings,
        source: Source,
        category: str = "tv",
        query: str | None = None,
    ) -> dict[str, Any]:
        step = self.plan_step(source, category, [query or category], [], detail_limit=0)
        if step is None:
            return {"ok": False, "status": "error", "error": "Could not build a test URL from category_paths or search_url_template."}
        step = step.model_copy(update={"detail_limit": 0})
        listings, notes = await self.discover(client, settings, source, step, RequestBudget(2))
        return {
            "ok": len(listings) > 0,
            "status": "ok" if listings else "error",
            "robots_allowed": True,
            "listings_found": len(listings),
            "sample_products": [
                {"name": x.name, "brand": x.brand, "price": min((o.price for o in x.offers if o.price), default=None), "url": x.url, "specs_count": len(x.specs)}
                for x in listings[:5]
            ],
            "error": None if listings else ("; ".join(notes) or "No listings found."),
        }
