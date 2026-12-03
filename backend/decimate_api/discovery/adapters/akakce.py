"""Akakce adapter: allowed category listings + JSON-LD + polite detail-page spec/offer extraction.

Compliance notes (checked against akakce.com/robots.txt and terms):
* Never passes Akakce filter query params (?s=, ?c=, ?f=, ?p1=, ?p2=, ?sayfa=) because
  robots.txt disallows them.
* Uses category listing pages (e.g. /televizyon.html) or /arama/?q=... (when no category
  mapping exists), both allowed by robots.txt.
* Spaces requests >= 3.0s and limits detail page fetches to top-ranked candidates.
"""

from __future__ import annotations

import html as html_lib
import re
from typing import Any
from urllib.parse import quote_plus, urljoin, urlparse

from bs4 import BeautifulSoup

from ...config import Settings
from ...db.models import Source
from ..http import AccessBlocked, BudgetExhausted, FetchFailed, PoliteHttpClient, RequestBudget, RobotsBlocked
from ..models import PlanStep, RawListing, RawOffer, RawSpec
from .base import (
    AdapterMeta,
    FEATURE_FLAG_RULES,
    clean_price,
    extract_html_spec_pairs,
    extract_jsonld_objects,
    extract_key_value_text_specs,
    filter_and_rank_listings,
    listing_from_product_jsonld,
    listings_from_itemlist,
)

DEFAULT_CATEGORY_PATHS: dict[str, str] = {
    "tv": "/televizyon.html",
    "laptop": "/laptop-notebook.html",
    "phone": "/cep-telefonu.html",
    "headphones": "/bluetooth-kulaklik.html",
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

    def _add(label: str, val: str) -> None:
        l = re.sub(r"\s+", " ", label).strip(" :-")
        v = re.sub(r"\s+", " ", val).strip(" :-")
        if 1 < len(l) <= 60 and 0 < len(v) <= 140 and (l.casefold(), v.casefold()) not in seen:
            seen.add((l.casefold(), v.casefold()))
            out.append(RawSpec(label=l, value=v, origin="description_text"))

    for match in _DESCRIPTIVE_TEXT_RE.finditer(unescaped):
        text = match.group(1).replace('\\"', '"').replace("\\/", "/")
        for part in text.split(","):
            seg = part.strip()
            if not seg:
                continue
            if ":" in seg:
                k, _, v = seg.partition(":")
                if k.strip() and v.strip():
                    _add(k, v)
                continue
            # Standalone capability markers
            if seg.upper() in ("HDR10", "HDR10+", "HLG", "HDR"):
                hdr_found.append(seg.upper())
            for key, pat in FEATURE_FLAG_RULES:
                if pat.search(seg):
                    _add(key, "Yes")
        if hdr_found:
            _add("HDR formats", ", ".join(dict.fromkeys(hdr_found)))

    # Fallback: table/dl or general key:value text if descriptiveText wasn't embedded
    if not out:
        out.extend(extract_html_spec_pairs(raw_html))
    return out


def _parse_akakce_html_cards(raw_html: str, *, page_url: str, source_key: str, source_name: str, retrieved_at: Any) -> list[RawListing]:
    """Fallback HTML card parser used mainly for /arama/?q=... when ItemList JSON-LD is absent."""
    soup = BeautifulSoup(raw_html, "html.parser")
    out: list[RawListing] = []
    seen_urls: set[str] = set()
    for li in soup.select("li[data-pr], ul#APL > li, ul.pl_v8 > li"):
        link = li.select_one("a[href*='.html'][title]") or li.select_one("a[href*='.html']")
        if not link:
            continue
        href = link.get("href") or ""
        if not href or "/click/" in href:
            continue
        abs_u = urljoin(page_url, str(href))
        if abs_u in seen_urls:
            continue
        name = (link.get("title") or link.get_text(" ", strip=True) or "").strip()
        if len(name) < 4:
            continue
        price_el = li.select_one(".pt_v8, .pt_v9, span[class*='pt']")
        price = clean_price(price_el.get_text(" ", strip=True) if price_el else "")
        img_el = li.select_one("img")
        img = None
        if img_el:
            src = img_el.get("data-src") or img_el.get("src")
            if isinstance(src, str) and src.strip():
                img = ("https:" + src) if src.startswith("//") else urljoin(page_url, src)
        seen_urls.add(abs_u)
        offers = [RawOffer(price=price, currency="TRY", url=abs_u)] if price else []
        out.append(
            RawListing(
                source_key=source_key,
                source_name=source_name,
                name=name,
                url=abs_u,
                page_url=page_url,
                image_url=img,
                offers=offers,
                retrieved_at=retrieved_at,
                detail_level="listing",
                source_type="retailer",
                aggregator=True,
            )
        )
    return out


class AkakceAdapter:
    meta = AdapterMeta(
        key="akakce",
        name="Akakçe Structured Catalog",
        description="Reads robots-permitted Akakçe category listings and product detail JSON-LD/spec metadata.",
        access_method="structured_html",
        supports_categories=["tv", "laptop", "phone", "headphones", "*"],
        supports_keyword_search=True,
        requires_credentials=False,
        default_config={
            "min_interval": 3.0,
            "max_pages": 1,
            "detail_limit": 5,
            "category_paths": DEFAULT_CATEGORY_PATHS,
        },
    )

    def allowed_hosts(self, source: Source) -> set[str]:
        host = (urlparse(source.base_url).hostname or "www.akakce.com").lower()
        return {host, "www.akakce.com", "akakce.com"}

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
        max_pages = max(1, min(int(cfg.get("max_pages", 1)), 2))
        d_limit = max(1, min(int(cfg.get("detail_limit", detail_limit)), 8))
        path = cat_paths.get(category)
        if path:
            paths = [path]
            if max_pages >= 2 and path.endswith(".html"):
                paths.append(path[:-5] + ",2.html")
            return PlanStep(
                source_key=source.key,
                method="category_listing",
                category=category,
                paths=paths,
                queries=queries[:2],
                max_pages=max_pages,
                detail_limit=d_limit,
            )
        return PlanStep(
            source_key=source.key,
            method="keyword_search",
            category=category,
            queries=queries[:2],
            max_pages=1,
            detail_limit=d_limit,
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
        min_interval = max(float(cfg.get("min_interval", 3.0)), 2.5)
        hosts = self.allowed_hosts(source)
        base = source.base_url.rstrip("/")
        notes: list[str] = []

        urls_to_fetch: list[str] = []
        if step.method == "category_listing":
            urls_to_fetch = [urljoin(base + "/", p.lstrip("/")) for p in step.paths]
        else:
            for q in step.queries[:2]:
                urls_to_fetch.append(f"{base}/arama/?q={quote_plus(q)}")

        listings: list[RawListing] = []
        seen_urls: set[str] = set()
        for url in urls_to_fetch:
            res = await client.get(url, allowed_hosts=hosts, min_interval=min_interval, budget=budget)
            objs = extract_jsonld_objects(res.text)
            found = listings_from_itemlist(
                objs,
                source_key=source.key,
                source_name=source.name,
                page_url=res.final_url,
                retrieved_at=res.retrieved_at,
                aggregator=True,
            )
            if not found:
                found = _parse_akakce_html_cards(
                    res.text,
                    page_url=res.final_url,
                    source_key=source.key,
                    source_name=source.name,
                    retrieved_at=res.retrieved_at,
                )
            for item in found:
                if item.url not in seen_urls:
                    seen_urls.add(item.url)
                    listings.append(item)

        if not listings:
            notes.append("No listings matched on category/search page.")
            return [], notes

        # Select top candidates locally before making detail-page fetches
        reqs_meta = step.filters.get("requirements", []) if isinstance(step.filters, dict) else []
        top_for_detail = filter_and_rank_listings(listings, reqs_meta, step.queries, step.detail_limit)

        enriched_by_url: dict[str, RawListing] = {l.url: l for l in listings}
        for item in top_for_detail:
            if not item.url or item.url == item.page_url:
                continue
            try:
                d_res = await client.get(item.url, allowed_hosts=hosts, min_interval=min_interval, budget=budget)
            except (BudgetExhausted, RobotsBlocked) as exc:
                notes.append(f"Stopped detail fetches: {exc}")
                break
            except FetchFailed as exc:
                notes.append(f"Detail page skipped ({item.url}): {exc}")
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
                aggregator=True,
            )
            desc_specs = _extract_akakce_descriptive_specs(d_res.text)
            if detail and detail.description:
                desc_specs.extend(extract_key_value_text_specs(detail.description))

            merged = detail or item.model_copy(update={"detail_level": "detail", "page_url": d_res.final_url, "retrieved_at": d_res.retrieved_at})
            # Merge specs from listing card + JSON-LD + descriptiveText without duplicates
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
            enriched_by_url[item.url] = merged

        return list(enriched_by_url.values()), notes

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
        base = source.base_url.rstrip("/")
        path = cat_paths.get(category)
        target = urljoin(base + "/", path.lstrip("/")) if path else f"{base}/arama/?q={quote_plus(query or category)}"
        hosts = self.allowed_hosts(source)
        res = await client.get(
            target,
            allowed_hosts=hosts,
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
        ) or _parse_akakce_html_cards(
            res.text,
            page_url=res.final_url,
            source_key=source.key,
            source_name=source.name,
            retrieved_at=res.retrieved_at,
        )
        samples = [
            {
                "name": x.name,
                "brand": x.brand,
                "price": min((o.price for o in x.offers if o.price), default=None),
                "url": x.url,
                "specs_count": len(x.specs),
            }
            for x in found[:5]
        ]
        return {
            "ok": len(found) > 0,
            "status": "ok" if found else "error",
            "robots_allowed": True,
            "url": res.final_url,
            "http_status": res.status,
            "listings_found": len(found),
            "sample_products": samples,
            "error": None if found else "Page fetched cleanly, but no structured product listings were extracted.",
        }
