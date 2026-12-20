"""Cimri robots-compliant category adapter.

Compliance notes:
* cimri.com/robots.txt disallows /arama, ?q=, ?sort=, ?filtre=, ?minPrice, ?maxPrice, ?marka=, and /api/.
* Only permitted category paths are requested. Anti-bot security verification challenges (HTTP 403)
  propagate as AccessRestrictedError without retry or bypass.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urljoin, urlparse

from ...budget_intent import normalized
from ...research_models import Brief
from ..html_parse import extract_jsonld_objects, extract_next_data, extract_product_cards, parse_price_try
from ..http import AccessRestrictedError, BudgetExceededError, NetworkFetchError, RequestBudget, RobotsDisallowedError, ScrapingHttpClient
from ..models import RawOffer, RawProductListing, RawSpec, SourcePlanStep
from .base import (
    AdapterMetadata,
    SourceConfigRecord,
    extract_html_table_specs,
    listing_from_product_jsonld,
    listings_from_itemlist,
    rank_listings_for_brief,
)

DEFAULT_CATEGORY_PATHS: dict[str, str] = {
    "television": "/televizyon",
    "laptop": "/dizustu-bilgisayar",
    "gaming laptop": "/oyun-bilgisayari",
    "smartphone": "/cep-telefonlari",
    "headphones": "/kulaklik",
    "wireless headphones": "/bluetooth-kulaklik",
    "kablosuz kulaklık": "/bluetooth-kulaklik",
    "bluetooth headphones": "/bluetooth-kulaklik",
    "monitor": "/monitor",
    "keyboard": "/klavye",
    "mechanical keyboard": "/klavye",
    "gaming keyboard": "/oyuncu-klavyesi",
    "mouse": "/mouse",
    "wireless mouse": "/mouse",
    "coffee machine": "/kahve-makinesi",
    "office chair": "/ofis-koltugu",
    "foundation": "/fondoten",
    "fondöten": "/fondoten",
    "mascara": "/maskara",
    "maskara": "/maskara",
    "lipstick": "/ruj",
    "ruj": "/ruj",
    "concealer": "/kapatici",
    "kapatıcı": "/kapatici",
    "blush": "/allik",
    "allık": "/allik",
    "powder": "/pudra",
    "pudra": "/pudra",
    "skincare": "/cilt-bakimi",
    "skincare moisturizer": "/nemlendirici-krem",
    "moisturizer": "/nemlendirici-krem",
    "face cream": "/yuz-kremi",
    "shampoo": "/sampuan",
    "perfume": "/parfum",
}


def _resolve_category_path(category: str, queries: list[str], cat_paths: dict[str, str]) -> str | None:
    keys = [category, *queries]
    for k in keys:
        kn = normalized(k).strip()
        if kn in cat_paths:
            return cat_paths[kn]
    for k in keys:
        kn = normalized(k).strip()
        for map_key, path in cat_paths.items():
            if len(map_key) >= 4 and (map_key in kn or kn in map_key):
                return path
    return None


def _walk_next(node: Any, *, base: str, page_url: str, source: SourceConfigRecord, retrieved_at: Any, out: list[RawProductListing], seen: set[str]) -> None:
    if isinstance(node, dict):
        title = node.get("title") or node.get("name") or node.get("productTitle")
        slug = node.get("url") or node.get("slug") or node.get("path")
        price = parse_price_try(node.get("minPrice") or node.get("price"))
        if isinstance(title, str) and len(title.strip()) >= 4 and price and isinstance(slug, str) and slug.strip():
            abs_u = urljoin(base + "/", slug.lstrip("/"))
            if abs_u not in seen:
                seen.add(abs_u)
                img = node.get("imageUrl") or node.get("image")
                img_u = urljoin(base, str(img)) if isinstance(img, str) and img.strip() else None
                specs = [
                    RawSpec(label=str(sp["name"]), value=str(sp["value"]), origin="structured")
                    for sp in (node.get("specs") or [])
                    if isinstance(sp, dict) and sp.get("name") and sp.get("value") is not None
                ]
                merchant = node.get("merchantName") or node.get("seller") or node.get("storeName")
                seller = str(merchant).strip() if isinstance(merchant, str) and merchant.strip() else None
                ext_url = node.get("merchantUrl") or node.get("offerUrl") or node.get("redirectUrl")
                offer_url = str(ext_url).strip() if isinstance(ext_url, str) and ext_url.startswith(("http://", "https://")) else abs_u
                out.append(
                    RawProductListing(
                        source_key=source.key,
                        source_name=source.name,
                        name=title.strip(),
                        url=abs_u,
                        page_url=page_url,
                        image_url=img_u,
                        brand=str(node["brandName"]).strip() if isinstance(node.get("brandName"), str) else None,
                        specs=specs,
                        offers=[RawOffer(price=price, currency="TRY", seller=seller, url=offer_url)],
                        retrieved_at=retrieved_at,
                        detail_level="listing",
                        aggregator=True,
                    )
                )
        for v in node.values():
            _walk_next(v, base=base, page_url=page_url, source=source, retrieved_at=retrieved_at, out=out, seen=seen)
    elif isinstance(node, list):
        for elem in node:
            _walk_next(elem, base=base, page_url=page_url, source=source, retrieved_at=retrieved_at, out=out, seen=seen)


def _extract_cimri(raw_html: str, *, base: str, page_url: str, source: SourceConfigRecord, retrieved_at: Any) -> list[RawProductListing]:
    found = listings_from_itemlist(
        extract_jsonld_objects(raw_html),
        source_key=source.key,
        source_name=source.name,
        page_url=page_url,
        retrieved_at=retrieved_at,
        aggregator=True,
    )
    if found:
        return found
    nd = extract_next_data(raw_html)
    if nd:
        out: list[RawProductListing] = []
        _walk_next(nd, base=base, page_url=page_url, source=source, retrieved_at=retrieved_at, out=out, seen=set())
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
            offers=[RawOffer(price=c["price"], currency="TRY", url=c["url"])] if c.get("price") else [],
            retrieved_at=retrieved_at,
            detail_level="listing",
            aggregator=True,
        )
        for c in extract_product_cards(raw_html, page_url)
    ]


class CimriAdapter:
    meta = AdapterMetadata(
        key="cimri",
        name="Cimri Category Reader",
        description="Robots-compliant category reader for Cimri (reports anti-bot challenges without bypass).",
        access_method="structured_html",
        supports_categories=["*"],
        supports_keyword_search=False,
        requires_credentials=False,
        default_config={
            "min_interval": 3.5,
            "max_pages": 1,
            "detail_limit": 4,
            "category_paths": DEFAULT_CATEGORY_PATHS,
        },
    )

    def allowed_hosts(self, source: SourceConfigRecord) -> set[str]:
        host = (urlparse(source.base_url).hostname or "www.cimri.com").lower()
        return {host, "www.cimri.com", "cimri.com"}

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
        max_pages = max(1, min(int(cfg.get("max_pages", 2)), 2))
        return SourcePlanStep(
            source_key=source.key,
            adapter=self.meta.key,
            method="category_listing",
            category=brief.category,
            paths=[path],
            queries=queries[:2],
            filters={"budget_try": brief.budget_try, "min_screen_inches": brief.min_screen_inches},
            max_pages=max_pages,
            detail_limit=min(detail_limit, int(cfg.get("detail_limit", 4))),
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
        base = source.base_url.rstrip("/")
        listings: list[RawProductListing] = []
        for path in step.paths:
            url = urljoin(base + "/", path.lstrip("/"))
            res = await client.get(url, allowed_hosts=self.allowed_hosts(source), min_interval=min_interval, budget=budget)
            listings.extend(_extract_cimri(res.text, base=base, page_url=res.final_url, source=source, retrieved_at=res.retrieved_at))
            if step.max_pages >= 2 and len(listings) < step.max_products and hasattr(client, "can_fetch"):
                page2 = f"{url}?page=2"
                if await client.can_fetch(page2, allowed_hosts=self.allowed_hosts(source)):
                    try:
                        res2 = await client.get(page2, allowed_hosts=self.allowed_hosts(source), min_interval=min_interval, budget=budget)
                        listings.extend(_extract_cimri(res2.text, base=base, page_url=res2.final_url, source=source, retrieved_at=res2.retrieved_at))
                    except (BudgetExceededError, RobotsDisallowedError, NetworkFetchError, AccessRestrictedError):
                        break
        notes = [] if listings else ["Category page returned HTTP 200 without extractable product cards."]
        by_url = {item.url: item for item in listings}
        top = rank_listings_for_brief(listings, step.filters.get("budget_try"),
                                      step.filters.get("min_screen_inches"), step.queries,
                                      step.detail_limit)
        for item in top:
            if not item.url or item.url == item.page_url:
                continue
            try:
                detail = await client.get(item.url, allowed_hosts=self.allowed_hosts(source),
                                          min_interval=min_interval, budget=budget)
            except (BudgetExceededError, RobotsDisallowedError, AccessRestrictedError) as exc:
                notes.append(f"Stopped detail fetches: {exc}")
                break
            except NetworkFetchError as exc:
                notes.append(f"Skipped detail page ({item.url}): {exc}")
                continue
            product = listing_from_product_jsonld(extract_jsonld_objects(detail.text),
                source_key=source.key, source_name=source.name, page_url=detail.final_url,
                retrieved_at=detail.retrieved_at, aggregator=True)
            if product:
                extra_specs = extract_html_table_specs(detail.text)
                if extra_specs:
                    seen_sp = {(s.label.casefold(), s.value.casefold()) for s in product.specs}
                    for sp in extra_specs:
                        if (sp.label.casefold(), sp.value.casefold()) not in seen_sp:
                            product.specs.append(sp)
                if not product.offers:
                    product.offers = item.offers
                if not product.image_url:
                    product.image_url = item.image_url
                by_url[item.url] = product
        return list(by_url.values()), notes

    async def enrich_url(
        self,
        client: ScrapingHttpClient,
        source: SourceConfigRecord,
        product_url: str,
        budget: RequestBudget,
    ) -> RawProductListing | None:
        cfg = source.config or {}
        res = await client.get(product_url, allowed_hosts=self.allowed_hosts(source),
                               min_interval=max(float(cfg.get("min_interval", 3.5)), 2.5), budget=budget)
        return listing_from_product_jsonld(extract_jsonld_objects(res.text), source_key=source.key,
                                           source_name=source.name, page_url=res.final_url,
                                           retrieved_at=res.retrieved_at, aggregator=True)

    async def test_connection(
        self,
        client: ScrapingHttpClient,
        source: SourceConfigRecord,
        category: str = "television",
        query: str | None = None,
    ) -> dict[str, Any]:
        cfg = source.config or {}
        cat_paths = {**DEFAULT_CATEGORY_PATHS, **(cfg.get("category_paths") or {})}
        path = cat_paths.get(category) or next(iter(cat_paths.values()), None)
        if not path:
            return {"ok": False, "status": "error", "error": f"No category path for '{category}'."}
        base = source.base_url.rstrip("/")
        target = urljoin(base + "/", path.lstrip("/"))
        res = await client.get(
            target,
            allowed_hosts=self.allowed_hosts(source),
            min_interval=max(float(cfg.get("min_interval", 3.5)), 2.5),
            budget=RequestBudget(2),
            use_cache=False,
        )
        found = _extract_cimri(res.text, base=base, page_url=res.final_url, source=source, retrieved_at=res.retrieved_at)
        return {
            "ok": len(found) > 0,
            "status": "operational" if found else "error",
            "robots_allowed": True,
            "url": res.final_url,
            "http_status": res.status,
            "listings_found": len(found),
            "sample_products": [
                {"name": x.name, "brand": x.brand, "price": min((o.price for o in x.offers if o.price), default=None), "url": x.url, "specs_count": len(x.specs)}
                for x in found[:5]
            ],
            "error": None if found else "No product listings extracted.",
        }
