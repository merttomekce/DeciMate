"""Cimri adapter: robots-compliant category listing adapter.

Compliance notes (verified against cimri.com/robots.txt):
* cimri.com/robots.txt disallows /arama, ?q=, ?sort=, ?filtre=, ?minPrice, ?maxPrice,
  ?marka=, and /api/. Therefore this adapter ONLY targets category paths (e.g. /televizyon)
  and NEVER performs keyword search or filter query requests.
* When cimri.com responds with HTTP 403 security verification ("Güvenlik doğrulaması | Cimri"),
  PoliteHttpClient raises AccessBlocked without any retry or bypass.
"""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from ...config import Settings
from ...db.models import Source
from ..http import PoliteHttpClient, RequestBudget
from ..models import PlanStep, RawListing, RawOffer, RawSpec
from .base import (
    AdapterMeta,
    clean_price,
    extract_jsonld_objects,
    listings_from_itemlist,
)

DEFAULT_CATEGORY_PATHS: dict[str, str] = {
    "tv": "/televizyon",
    "laptop": "/dizustu-bilgisayar",
    "phone": "/cep-telefonlari",
    "headphones": "/kulaklik",
}

_NEXT_DATA_RE = re.compile(r'<script[^>]+id=["\']__NEXT_DATA__["\'][^>]*>(.*?)</script>', re.I | re.S)


def _walk_next_products(node: Any, *, base_url: str, page_url: str, source_key: str, source_name: str, retrieved_at: Any, out: list[RawListing], seen: set[str]) -> None:
    if isinstance(node, dict):
        title = node.get("title") or node.get("name") or node.get("productTitle")
        slug = node.get("url") or node.get("slug") or node.get("path")
        price_raw = node.get("minPrice") or node.get("price") or (node.get("priceInfo") or {}).get("price") if isinstance(node.get("priceInfo"), dict) else None
        price = clean_price(price_raw)
        if isinstance(title, str) and len(title.strip()) >= 4 and price and isinstance(slug, str) and slug.strip():
            abs_u = urljoin(base_url + "/", slug.lstrip("/"))
            if abs_u not in seen:
                seen.add(abs_u)
                brand = node.get("brandName") or (node.get("brand") if isinstance(node.get("brand"), str) else None)
                img = node.get("imageUrl") or node.get("image")
                img_u = urljoin(base_url, str(img)) if isinstance(img, str) and img.strip() else None
                specs: list[RawSpec] = []
                if isinstance(node.get("specs"), list):
                    for sp in node["specs"]:
                        if isinstance(sp, dict) and sp.get("name") and sp.get("value") is not None:
                            specs.append(RawSpec(label=str(sp["name"]), value=str(sp["value"]), origin="structured"))
                out.append(
                    RawListing(
                        source_key=source_key,
                        source_name=source_name,
                        name=title.strip(),
                        url=abs_u,
                        page_url=page_url,
                        image_url=img_u,
                        brand=str(brand).strip() if brand else None,
                        specs=specs,
                        offers=[RawOffer(price=price, currency="TRY", url=abs_u)],
                        retrieved_at=retrieved_at,
                        detail_level="listing",
                        source_type="retailer",
                        aggregator=True,
                    )
                )
        for v in node.values():
            _walk_next_products(v, base_url=base_url, page_url=page_url, source_key=source_key, source_name=source_name, retrieved_at=retrieved_at, out=out, seen=seen)
    elif isinstance(node, list):
        for item in node:
            _walk_next_products(item, base_url=base_url, page_url=page_url, source_key=source_key, source_name=source_name, retrieved_at=retrieved_at, out=out, seen=seen)


def _extract_cimri_listings(raw_html: str, *, base_url: str, page_url: str, source_key: str, source_name: str, retrieved_at: Any) -> list[RawListing]:
    objs = extract_jsonld_objects(raw_html)
    found = listings_from_itemlist(
        objs,
        source_key=source_key,
        source_name=source_name,
        page_url=page_url,
        retrieved_at=retrieved_at,
        aggregator=True,
    )
    if found:
        return found

    m = _NEXT_DATA_RE.search(raw_html)
    if m:
        try:
            payload = json.loads(m.group(1))
            out: list[RawListing] = []
            _walk_next_products(
                payload,
                base_url=base_url,
                page_url=page_url,
                source_key=source_key,
                source_name=source_name,
                retrieved_at=retrieved_at,
                out=out,
                seen=set(),
            )
            if out:
                return out
        except ValueError:
            pass

    soup = BeautifulSoup(raw_html, "html.parser")
    cards: list[RawListing] = []
    seen_u: set[str] = set()
    for art in soup.select("article, div[data-product-id], a[data-testid*='product']"):
        a = art if art.name == "a" else art.select_one("a[href]")
        if not a:
            continue
        href = str(a.get("href") or "")
        if not href or "/offer/" in href or "/click" in href:
            continue
        abs_u = urljoin(base_url, href)
        if abs_u in seen_u:
            continue
        title_el = art.select_one("h2, h3, [title]")
        name = ((title_el.get("title") if title_el else None) or (title_el.get_text(" ", strip=True) if title_el else "") or a.get_text(" ", strip=True)).strip()
        if len(name) < 4:
            continue
        price = None
        for p_el in art.select("[class*='price'], [class*='Price'], span"):
            cand_p = clean_price(p_el.get_text(" ", strip=True))
            if cand_p and cand_p >= 100:
                price = cand_p
                break
        if price is None:
            continue
        img_el = art.select_one("img")
        img = urljoin(base_url, str(img_el.get("src"))) if img_el and img_el.get("src") else None
        seen_u.add(abs_u)
        cards.append(
            RawListing(
                source_key=source_key,
                source_name=source_name,
                name=name,
                url=abs_u,
                page_url=page_url,
                image_url=img,
                offers=[RawOffer(price=price, currency="TRY", url=abs_u)],
                retrieved_at=retrieved_at,
                detail_level="listing",
                source_type="retailer",
                aggregator=True,
            )
        )
    return cards


class CimriAdapter:
    meta = AdapterMeta(
        key="cimri",
        name="Cimri Category Adapter",
        description="Robots-compliant category reader for Cimri (respects /arama disallow & reports anti-bot challenges honestly).",
        access_method="structured_html",
        supports_categories=["tv", "laptop", "phone", "headphones"],
        supports_keyword_search=False,
        requires_credentials=False,
        default_config={
            "min_interval": 3.5,
            "max_pages": 1,
            "detail_limit": 4,
            "category_paths": DEFAULT_CATEGORY_PATHS,
        },
    )

    def allowed_hosts(self, source: Source) -> set[str]:
        host = (urlparse(source.base_url).hostname or "www.cimri.com").lower()
        return {host, "www.cimri.com", "cimri.com"}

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
        cat_paths = {**DEFAULT_CATEGORY_PATHS, **(cfg.get("category_paths") or {})}
        path = cat_paths.get(category)
        if not path:
            return None
        return PlanStep(
            source_key=source.key,
            method="category_listing",
            category=category,
            paths=[path],
            queries=queries[:2],
            max_pages=1,
            detail_limit=min(detail_limit, int(cfg.get("detail_limit", 4))),
        )

    async def discover(
        self,
        client: PoliteHttpClient,
        settings: Settings,
        source: Source,
        step: PlanStep,
        budget: RequestBudget,
    ) -> tuple[list[RawListing], list[str]]:
        cfg = source.config or {}
        min_interval = max(float(cfg.get("min_interval", 3.5)), 2.5)
        hosts = self.allowed_hosts(source)
        base = source.base_url.rstrip("/")
        listings: list[RawListing] = []
        for path in step.paths:
            url = urljoin(base + "/", path.lstrip("/"))
            # Note: AccessBlocked (HTTP 403 challenge) is intentionally allowed to propagate.
            res = await client.get(url, allowed_hosts=hosts, min_interval=min_interval, budget=budget)
            listings.extend(
                _extract_cimri_listings(
                    res.text,
                    base_url=base,
                    page_url=res.final_url,
                    source_key=source.key,
                    source_name=source.name,
                    retrieved_at=res.retrieved_at,
                )
            )
        notes = [] if listings else ["Category page returned 200 but yielded no product cards."]
        return listings, notes

    async def test_connection(
        self,
        client: PoliteHttpClient,
        settings: Settings,
        source: Source,
        category: str = "tv",
        query: str | None = None,
    ) -> dict[str, Any]:
        cfg = source.config or {}
        cat_paths = {**DEFAULT_CATEGORY_PATHS, **(cfg.get("category_paths") or {})}
        path = cat_paths.get(category) or next(iter(cat_paths.values()), None)
        if not path:
            return {"ok": False, "status": "error", "error": f"No category path configured for '{category}'."}
        base = source.base_url.rstrip("/")
        target = urljoin(base + "/", path.lstrip("/"))
        res = await client.get(
            target,
            allowed_hosts=self.allowed_hosts(source),
            min_interval=max(float(cfg.get("min_interval", 3.5)), 2.5),
            budget=RequestBudget(2),
            use_cache=False,
        )
        found = _extract_cimri_listings(
            res.text,
            base_url=base,
            page_url=res.final_url,
            source_key=source.key,
            source_name=source.name,
            retrieved_at=res.retrieved_at,
        )
        return {
            "ok": len(found) > 0,
            "status": "ok" if found else "error",
            "robots_allowed": True,
            "url": res.final_url,
            "http_status": res.status,
            "listings_found": len(found),
            "sample_products": [
                {"name": x.name, "brand": x.brand, "price": min((o.price for o in x.offers if o.price), default=None), "url": x.url, "specs_count": len(x.specs)}
                for x in found[:5]
            ],
            "error": None if found else "No structured listings extracted.",
        }
