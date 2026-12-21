"""Fiyatgetir.com general-purpose price comparison adapter.

Compliance notes:
* Strictly respects https://fiyatgetir.com/robots.txt:
  - Permitted: /Default/SearchSuggest?q=..., /products/<slug>, /products/<slug>?page=2, /p/<slug>.
  - Disallowed (never fetched by crawler): /Search, /Redirect/, /redirect/, /api/, /catalog/comparison-rows,
    and filter/query/sort parameters (?filterQuery=, ?query=, ?minPrice=, ?maxPrice=, ?sort=).
* Outbound /Redirect/Market?... links extracted from offers are stored strictly as user-clickable
  store-offer links paired with their verified retailer name — never requested by DeciMate's HTTP client.
"""

from __future__ import annotations

import html as html_lib
import json
import re
from typing import Any
from urllib.parse import quote_plus, urljoin, urlparse

from ...budget_intent import normalized
from ...research_models import Brief
from ..html_parse import extract_jsonld_objects, parse_price_try
from ..http import (
    AccessRestrictedError,
    BudgetExceededError,
    NetworkFetchError,
    RequestBudget,
    RobotsDisallowedError,
    ScrapingHttpClient,
)
from ..models import (
    DEFAULT_DETAIL_LIMIT_PER_SOURCE,
    DEFAULT_MAX_PAGES_PER_SOURCE,
    DEFAULT_MAX_PRODUCTS_PER_SOURCE,
    RawOffer,
    RawProductListing,
    RawSpec,
    SourcePlanStep,
)
from ..redirects import resolve_offer_redirect
from .base import AdapterMetadata, SourceConfigRecord, listing_from_product_jsonld, rank_listings_for_brief

DEFAULT_CATEGORY_PATHS: dict[str, str] = {
    "television": "/products/smarttelevizyon",
    "televizyon": "/products/smarttelevizyon",
    "laptop": "/products/laptop-gaming-laptop",
    "gaming laptop": "/products/laptop-gaming-laptop",
    "notebook": "/products/laptop-gaming-laptop",
    "monitor": "/products/monitor-k25",
    "monitör": "/products/monitor-k25",
    "smartphone": "/products/telefon-c-2add",
    "telefon": "/products/telefon-c-2add",
    "headphones": "/products/bluetooth-kulaklik-k485",
    "kulaklık": "/products/bluetooth-kulaklik-k485",
    "wireless headphones": "/products/bluetooth-kulaklik-k485-kablosuz-kulaklik",
    "kablosuz kulaklık": "/products/bluetooth-kulaklik-k485-kablosuz-kulaklik",
    "bluetooth headphones": "/products/bluetooth-kulaklik-k485-kablosuz-kulaklik",
    "keyboard": "/products/klavye-k58031",
    "klavye": "/products/klavye-k58031",
    "mechanical keyboard": "/products/klavye-k58031-mekanik-klavye",
    "mekanik klavye": "/products/klavye-k58031-mekanik-klavye",
    "gaming keyboard": "/products/klavye-k58031-gaming-klavye",
    "oyuncu klavyesi": "/products/klavye-k58031-gaming-klavye",
    "mouse": "/products/1590-mouse-trf",
    "wireless mouse": "/products/1590-mouse-trf-kablosuz-mouse",
    "foundation": "/products/fondoten",
    "fondöten": "/products/fondoten",
    "lipstick": "/products/ruj",
    "ruj": "/products/ruj",
    "concealer": "/products/yuz-makyaji-k1721",
    "blush": "/products/yuz-makyaji-k1721",
    "powder": "/products/yuz-makyaji-k1721",
    "makeup": "/products/makyaj",
    "makyaj": "/products/makyaj",
    "skincare": "/products/cilt-bakim-c-1675",
    "moisturizer": "/products/nemlendiriciler-c-1682",
    "face cream": "/products/yuz-bakim-urunleri-c-1676",
}

_TAG_RE = re.compile(r"<[^>]+>")
_ARTICLE_RE = re.compile(r'<article\s+class=["\'][^"\']*product-comparison-row[^"\']*["\'][^>]*>(.*?)</article>', re.I | re.S)
_TITLE_LINK_RE = re.compile(r'<a[^>]+class=["\'][^"\']*product-comparison-title[^"\']*["\'][^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', re.I | re.S)
_CARD_IMG_RE = re.compile(r'<img[^>]+class=["\'][^"\']*product-comparison-image[^"\']*["\'][^>]+src=["\']([^"\']+)["\']', re.I)
_OFFER_BLOCK_RE = re.compile(r'<div\s+class=["\']product-comparison-offer["\'][^>]*>(.*?)</div>\s*(?=<div\s+class=["\']product-comparison-offer["\']|</div>)', re.I | re.S)
_OFFER_LABEL_RE = re.compile(r'class=["\']product-comparison-offer-label["\'][^>]*>(.*?)</div>', re.I | re.S)
_OFFER_PRICE_RE = re.compile(r'class=["\']product-comparison-price["\'][^>]*>(.*?)</div>', re.I | re.S)
_OFFER_MARKET_RE = re.compile(r'<a[^>]+class=["\']product-comparison-market["\'][^>]+href=["\']([^"\']+)["\'][^>]*>.*?alt=["\']([^"\']+)["\']', re.I | re.S)
_OFFER_SIMPLE_MARKET_RE = re.compile(r'<a[^>]+href=["\'](/Redirect/Market\?[^"\']+)["\'][^>]*>(.*?)</a>', re.I | re.S)
_PAGE2_RE = re.compile(r'href=["\']([^"\']*\?page=2(?:&[^"\']*)?)["\']', re.I)

# Detail page /p/<slug> patterns
_H1_RE = re.compile(r"<h1[^>]*>(.*?)</h1>", re.I | re.S)
_DETAIL_OFFER_LI_RE = re.compile(r'<li[^>]+class=["\'][^"\']*pl-item[^"\']*["\']([^>]*)>(.*?)</li>', re.I | re.S)
_DATA_MARKET_RE = re.compile(r'data-offer-market=["\']([^"\']+)["\']', re.I)
_DATA_PRICE_RE = re.compile(r'data-offer-price=["\']([^"\']+)["\']', re.I)
_PL_LINK_RE = re.compile(r'<a[^>]+href=["\'](/Redirect/Market\?[^"\']+)["\']', re.I)
_PL_LOGO_ALT_RE = re.compile(r'<img[^>]+alt=["\']([^"\']+)["\']', re.I)
_DETAIL_IMG_RE = re.compile(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']', re.I)
_SPEC_TABLE_RE = re.compile(r'<table[^>]+class=["\'][^"\']*product-specification__table[^"\']*["\'][^>]*>(.*?)</table>', re.I | re.S)
_SPEC_ROW_RE = re.compile(r"<tr[^>]*>\s*<th[^>]*>(.*?)</th>\s*<td[^>]*>(.*?)</td>\s*</tr>", re.I | re.S)
_SKIP_SPEC_LABELS = {"ürün", "urun", "market", "kargo", "mağaza", "magaza"}


def _clean_text(fragment: str) -> str:
    return " ".join(html_lib.unescape(_TAG_RE.sub(" ", fragment)).split())


def _clean_product_url(raw_url: str, base: str) -> str:
    abs_u = urljoin(base.rstrip("/") + "/", raw_url.lstrip("/"))
    parsed = urlparse(abs_u)
    return f"{parsed.scheme}://{parsed.netloc}{parsed.path}"


def _parse_availability(label: str | None) -> str | None:
    if not label:
        return None
    low = normalized(label)
    if "stokta" in low and "yok" not in low:
        return "In stock"
    if "yok" in low or "tükendi" in low or "tukendi" in low:
        return "Out of stock"
    return None


def _pick_category_from_suggest(categories: list[dict[str, Any]], query: str, category: str) -> str | None:
    if not categories:
        return None
    q_norm = normalized(f"{query} {category}")
    q_tokens = {t for t in re.findall(r"[a-z0-9çğıöşü]+", q_norm) if len(t) >= 3}
    if not q_tokens:
        return None
    best: tuple[int, str] | None = None
    for entry in categories:
        if not isinstance(entry, dict):
            continue
        url = str(entry.get("url") or "").strip()
        name = str(entry.get("name") or "").strip()
        if not url.startswith("/products/") or "?" in url:
            continue
        cat_norm = normalized(f"{name} {url}")
        # Reject unrelated appliance hubs (e.g. "Hava Temizleyici, Nemlendirici" when searching skincare moisturizer).
        if "hava" in cat_norm and "hava" not in q_norm:
            continue
        if "temizleyici" in cat_norm and "temizleyici" not in q_norm and "cleanser" not in q_norm:
            continue
        if "aksesuar" in cat_norm and "aksesuar" not in q_norm:
            continue
        if "kilif" in cat_norm and "kilif" not in q_norm and "case" not in q_norm:
            continue
        if "switch" in cat_norm and "switch" not in q_norm:
            continue
        c_tokens = {t for t in re.findall(r"[a-z0-9çğıöşü]+", cat_norm) if len(t) >= 3}
        overlap = len(q_tokens & c_tokens)
        if overlap == 0:
            # Allow substring match for stems like "nemlendirici" <-> "nemlendiriciler"
            if any(qt in cat_norm for qt in q_tokens if len(qt) >= 4):
                overlap = 1
        if overlap > 0:
            # Prefer tighter category names when overlap ties
            score = overlap * 10 - min(len(c_tokens), 9)
            if best is None or score > best[0]:
                best = (score, url)
    return best[1] if best else None


def parse_fiyatgetir_suggest(
    payload: dict[str, Any],
    *,
    base: str,
    page_url: str,
    source: SourceConfigRecord,
    retrieved_at: Any,
    category_hint: str,
) -> tuple[list[RawProductListing], list[dict[str, Any]]]:
    products: list[RawProductListing] = []
    seen: set[str] = set()
    for p in payload.get("products") or []:
        if not isinstance(p, dict):
            continue
        name = html_lib.unescape(str(p.get("name") or "")).strip()
        raw_url = str(p.get("url") or "").strip()
        if not name or not raw_url.startswith("/p/"):
            continue
        prod_url = _clean_product_url(raw_url, base)
        if prod_url in seen:
            continue
        seen.add(prod_url)
        img = str(p.get("imageUrl") or "").strip() or None
        price = parse_price_try(p.get("price"))
        offers = [RawOffer(price=price, currency="TRY", url=prod_url)] if price is not None and price > 0 else []
        products.append(
            RawProductListing(
                source_key=source.key,
                source_name=source.name,
                name=name[:240],
                url=prod_url,
                page_url=page_url,
                image_url=img if img and img.startswith("http") else None,
                category_hint=category_hint,
                offers=offers,
                retrieved_at=retrieved_at,
                detail_level="listing",
                aggregator=True,
            )
        )
    cats = [c for c in (payload.get("categories") or []) if isinstance(c, dict)]
    return products, cats


def parse_fiyatgetir_category_html(
    raw_html: str,
    *,
    base: str,
    page_url: str,
    source: SourceConfigRecord,
    retrieved_at: Any,
    category_hint: str,
) -> list[RawProductListing]:
    """Parse ONLY main grid <article class='product-comparison-row'> cards (ignores navbar search dropdowns)."""
    out: list[RawProductListing] = []
    seen: set[str] = set()
    for m in _ARTICLE_RE.finditer(raw_html):
        block = m.group(1)
        tm = _TITLE_LINK_RE.search(block)
        if not tm:
            continue
        raw_href, raw_title = html_lib.unescape(tm.group(1)), _clean_text(tm.group(2))
        if not raw_href.startswith("/p/") or len(raw_title) < 3:
            continue
        prod_url = _clean_product_url(raw_href, base)
        if prod_url in seen:
            continue
        seen.add(prod_url)

        im = _CARD_IMG_RE.search(block)
        img_url = html_lib.unescape(im.group(1)) if im else None
        if img_url and not img_url.startswith("http"):
            img_url = urljoin(base.rstrip("/") + "/", img_url.lstrip("/"))

        offers: list[RawOffer] = []
        avail: str | None = None
        seen_off: set[tuple[str, float]] = set()
        for om in _OFFER_BLOCK_RE.finditer(block):
            ob = om.group(1)
            pm = _OFFER_PRICE_RE.search(ob)
            price = parse_price_try(_clean_text(pm.group(1))) if pm else None
            if price is None or price <= 0:
                continue
            lm = _OFFER_LABEL_RE.search(ob)
            off_avail = _parse_availability(_clean_text(lm.group(1)) if lm else None)
            if not avail and off_avail:
                avail = off_avail
            seller: str | None = None
            offer_url = prod_url
            mm = _OFFER_MARKET_RE.search(ob)
            if mm:
                offer_url = urljoin(base.rstrip("/") + "/", html_lib.unescape(mm.group(1)).lstrip("/"))
                seller = html_lib.unescape(mm.group(2)).strip() or None
            else:
                sm = _OFFER_SIMPLE_MARKET_RE.search(ob)
                if sm:
                    offer_url = urljoin(base.rstrip("/") + "/", html_lib.unescape(sm.group(1)).lstrip("/"))
                    alt_m = _PL_LOGO_ALT_RE.search(sm.group(2))
                    seller = html_lib.unescape(alt_m.group(1)).strip() if alt_m else (_clean_text(sm.group(2)) or None)
            sig = ((seller or "").casefold(), round(price, 2))
            if sig in seen_off:
                continue
            seen_off.add(sig)
            offers.append(
                RawOffer(
                    price=price,
                    currency="TRY",
                    seller=seller,
                    url=offer_url,
                    original_url=offer_url,
                    availability=off_avail,
                )
            )

        out.append(
            RawProductListing(
                source_key=source.key,
                source_name=source.name,
                name=raw_title[:240],
                url=prod_url,
                page_url=page_url,
                image_url=img_url,
                category_hint=category_hint,
                availability=avail,
                offers=offers,
                retrieved_at=retrieved_at,
                detail_level="listing",
                aggregator=True,
            )
        )
    return out


def parse_fiyatgetir_detail_html(
    raw_html: str,
    *,
    base: str,
    page_url: str,
    source: SourceConfigRecord,
    retrieved_at: Any,
    fallback: RawProductListing | None = None,
) -> RawProductListing | None:
    hm = _H1_RE.search(raw_html)
    name = _clean_text(hm.group(1)) if hm else (fallback.name if fallback else "")
    if len(name) < 3:
        return None
    prod_url = _clean_product_url(page_url, base)

    img_m = _DETAIL_IMG_RE.search(raw_html)
    img_url = html_lib.unescape(img_m.group(1)) if img_m else (fallback.image_url if fallback else None)

    offers: list[RawOffer] = []
    seen_off: set[tuple[str, float]] = set()
    for lm in _DETAIL_OFFER_LI_RE.finditer(raw_html):
        attrs, body = lm.group(1), lm.group(2)
        mk_m = _DATA_MARKET_RE.search(attrs)
        pr_m = _DATA_PRICE_RE.search(attrs)
        seller = html_lib.unescape(mk_m.group(1)).strip() if mk_m else None
        if not seller:
            alt_m = _PL_LOGO_ALT_RE.search(body)
            seller = html_lib.unescape(alt_m.group(1)).strip() if alt_m else None
        price = parse_price_try(pr_m.group(1)) if pr_m else None
        if price is None:
            pm = re.search(r'pl-price-main["\'][^>]*>(.*?)</strong>', body, re.I | re.S)
            price = parse_price_try(_clean_text(pm.group(1))) if pm else None
        if price is None or price <= 0:
            continue
        link_m = _PL_LINK_RE.search(body)
        offer_url = urljoin(base.rstrip("/") + "/", html_lib.unescape(link_m.group(1)).lstrip("/")) if link_m else prod_url
        sig = ((seller or "").casefold(), round(price, 2))
        if sig in seen_off:
            continue
        seen_off.add(sig)
        offers.append(
            RawOffer(
                price=price,
                currency="TRY",
                seller=seller,
                url=offer_url,
                original_url=offer_url,
            )
        )

    if not offers and fallback and fallback.offers:
        offers = list(fallback.offers)

    brand: str | None = fallback.brand if fallback else None
    availability: str | None = fallback.availability if fallback else None
    specs: list[RawSpec] = list(fallback.specs) if fallback else []
    seen_sp = {(s.label.casefold(), s.value.casefold()) for s in specs}

    tm = _SPEC_TABLE_RE.search(raw_html)
    if tm:
        for rm in _SPEC_ROW_RE.finditer(tm.group(1)):
            lbl = _clean_text(rm.group(1))
            val = _clean_text(rm.group(2))
            if not lbl or not val:
                continue
            low = normalized(lbl)
            if low == "marka":
                brand = val[:120]
            elif low == "stok durumu":
                parsed_av = _parse_availability(val)
                if parsed_av:
                    availability = parsed_av
            elif low in _SKIP_SPEC_LABELS:
                continue
            elif (lbl.casefold(), val.casefold()) not in seen_sp:
                seen_sp.add((lbl.casefold(), val.casefold()))
                specs.append(RawSpec(label=lbl[:60], value=val[:160], origin="structured"))

    jld_detail = listing_from_product_jsonld(
        extract_jsonld_objects(raw_html),
        source_key=source.key,
        source_name=source.name,
        page_url=page_url,
        retrieved_at=retrieved_at,
        aggregator=True,
    )
    reviews = list(jld_detail.reviews) if jld_detail else []
    avg_rating = jld_detail.average_rating if jld_detail else None
    rev_count = jld_detail.review_count if jld_detail else None

    return RawProductListing(
        source_key=source.key,
        source_name=source.name,
        name=name[:240],
        url=prod_url,
        page_url=page_url,
        image_url=img_url,
        brand=brand,
        category_hint=fallback.category_hint if fallback else None,
        availability=availability,
        specs=specs,
        offers=offers,
        reviews=reviews,
        average_rating=avg_rating,
        review_count=rev_count,
        retrieved_at=retrieved_at,
        detail_level="detail",
        aggregator=True,
    )


def _extract_brand_hint(filters: dict[str, Any] | None) -> str | None:
    if not filters:
        return None
    for req in filters.get("requirements") or []:
        if isinstance(req, dict) and str(req.get("name") or "").strip().casefold() == "brand":
            val = str(req.get("value") or "").strip()
            if val:
                return val
    return None


def _matches_brand(item: RawProductListing, brand_hint: str | None) -> bool:
    if not brand_hint:
        return False
    b = normalized(brand_hint).strip()
    if not b:
        return False
    hay = normalized(f"{item.brand or ''} {item.name}")
    return b in hay


async def _resolve_listing_offers(
    client: ScrapingHttpClient,
    listings: list[RawProductListing],
    *,
    budget: RequestBudget | None = None,
    max_offers_per_product: int = 3,
    min_interval: float = 0.6,
) -> list[str]:
    notes: list[str] = []
    resolved_count = 0
    unresolved_count = 0
    for item in listings:
        # Resolve lowest-priced offers that have a verified retailer name and redirect URL
        ordered = sorted(item.offers, key=lambda o: o.price if o.price is not None else 9e9)
        seen_ret: set[str] = set()
        attempted = 0
        for off in ordered:
            if not off.url or "/redirect/market" not in off.url.lower():
                continue
            rk = (off.seller or "").casefold()
            if rk and rk in seen_ret:
                off.original_url = off.original_url or off.url
                off.url = None
                off.redirect_type = "duplicate_retailer"
                continue
            if attempted >= max_offers_per_product:
                off.original_url = off.original_url or off.url
                off.url = None
                off.redirect_type = "skipped_limit"
                continue
            if rk:
                seen_ret.add(rk)
            attempted += 1
            off.original_url = off.original_url or off.url
            res = await resolve_offer_redirect(
                client,
                off.original_url,
                expected_seller=off.seller,
                min_interval=min_interval,
                budget=budget,
            )
            off.redirect_type = res.redirect_type
            if res.verified and res.resolved_url:
                off.url = res.resolved_url
                resolved_count += 1
            else:
                off.url = None
                unresolved_count += 1
    if resolved_count or unresolved_count:
        notes.append(f"fiyatgetir_redirects:resolved={resolved_count},unresolved={unresolved_count}")
    return notes


def _resolve_default_path(category: str, queries: list[str], cat_paths: dict[str, str]) -> str | None:
    for k in (category, *queries):
        kn = normalized(k).strip()
        if kn in cat_paths:
            return cat_paths[kn]
    for k in (category, *queries):
        kn = normalized(k).strip()
        for map_key, path in cat_paths.items():
            if len(map_key) >= 4 and (map_key in kn or kn in map_key):
                return path
    return None


class FiyatgetirAdapter:
    meta = AdapterMetadata(
        key="fiyatgetir",
        name="Fiyatgetir",
        description="Robots-compliant price comparison adapter for Fiyatgetir.com using SearchSuggest, category grids, and detail offer pages.",
        access_method="structured_html",
        supports_categories=["*"],
        supports_keyword_search=True,
        requires_credentials=False,
        default_config={
            "min_interval": 2.0,
            "max_pages": DEFAULT_MAX_PAGES_PER_SOURCE,
            "max_products": DEFAULT_MAX_PRODUCTS_PER_SOURCE,
            "detail_limit": DEFAULT_DETAIL_LIMIT_PER_SOURCE,
            "category_paths": DEFAULT_CATEGORY_PATHS,
        },
    )

    def allowed_hosts(self, source: SourceConfigRecord) -> set[str]:
        host = (urlparse(source.base_url).hostname or "fiyatgetir.com").lower()
        return {host, "fiyatgetir.com", "www.fiyatgetir.com"}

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
        path = _resolve_default_path(brief.category, queries, cat_paths)
        max_pages = max(1, min(int(cfg.get("max_pages", DEFAULT_MAX_PAGES_PER_SOURCE)), 2))
        max_prods = max(1, min(int(cfg.get("max_products", DEFAULT_MAX_PRODUCTS_PER_SOURCE)), 25))
        d_limit = max(0, min(int(cfg.get("detail_limit", max(detail_limit, 8))), 8))
        filters: dict[str, Any] = {
            "budget_try": brief.budget_try,
            "min_screen_inches": brief.min_screen_inches,
        }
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
        return SourcePlanStep(
            source_key=source.key,
            adapter=self.meta.key,
            method="keyword_search",
            scraping_strategy="site_specific",
            category=brief.category,
            paths=[path] if path else [],
            queries=queries[:2] or [brief.category],
            filters=filters,
            max_pages=max_pages,
            max_products=max_prods,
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
        min_interval = max(float(cfg.get("min_interval", 2.0)), 1.5)
        hosts = self.allowed_hosts(source)
        base = source.base_url.rstrip("/")
        notes: list[str] = []
        primary_q = (step.queries[0] if step.queries else step.category).strip()
        brand_hint = _extract_brand_hint(step.filters)

        suggest_products: list[RawProductListing] = []
        suggest_seen: set[str] = set()
        discovered_cat_path: str | None = None

        # 1. Robots-permitted predictive search JSON endpoint (brand-aware when Brand requirement exists)
        suggest_queries: list[str] = []
        if brand_hint and normalized(brand_hint) not in normalized(primary_q):
            suggest_queries.append(f"{brand_hint} {primary_q}")
        suggest_queries.append(primary_q)

        for idx, sq in enumerate(suggest_queries):
            if idx > 0 and len(suggest_products) >= 4:
                break
            suggest_url = f"{base}/Default/SearchSuggest?q={quote_plus(sq)}"
            try:
                s_res = await client.get(suggest_url, allowed_hosts=hosts, min_interval=min_interval, budget=budget)
                payload = json.loads(s_res.text)
                if isinstance(payload, dict):
                    prods, cats = parse_fiyatgetir_suggest(
                        payload,
                        base=base,
                        page_url=s_res.final_url,
                        source=source,
                        retrieved_at=s_res.retrieved_at,
                        category_hint=step.category,
                    )
                    for p in prods:
                        if p.url not in suggest_seen:
                            suggest_seen.add(p.url)
                            suggest_products.append(p)
                    if not discovered_cat_path:
                        discovered_cat_path = _pick_category_from_suggest(cats, primary_q, step.category)
                        if discovered_cat_path:
                            notes.append(f"Discovered category path from SearchSuggest: {discovered_cat_path}")
            except AccessRestrictedError:
                raise
            except (BudgetExceededError, RobotsDisallowedError, NetworkFetchError, json.JSONDecodeError) as exc:
                notes.append(f"SearchSuggest skipped/failed ({sq}): {exc}")

        # 2. Fetch up to max_pages of the curated or discovered category page
        # Prefer curated leaf categories when SearchSuggest points to a hub or empty slug.
        cat_path = step.paths[0] if step.paths else discovered_cat_path
        if discovered_cat_path and not step.paths:
            cat_path = discovered_cat_path
        grid_listings: list[RawProductListing] = []
        if cat_path:
            cat_url = urljoin(base + "/", cat_path.lstrip("/"))
            try:
                c_res = await client.get(cat_url, allowed_hosts=hosts, min_interval=min_interval, budget=budget)
                grid_listings.extend(
                    parse_fiyatgetir_category_html(
                        c_res.text,
                        base=base,
                        page_url=c_res.final_url,
                        source=source,
                        retrieved_at=c_res.retrieved_at,
                        category_hint=step.category,
                    )
                )
                # If curated slug returned 0 grid rows and SearchSuggest offered a different slug, try it once.
                if not grid_listings and discovered_cat_path and discovered_cat_path != cat_path:
                    alt_url = urljoin(base + "/", discovered_cat_path.lstrip("/"))
                    if await client.can_fetch(alt_url, allowed_hosts=hosts):
                        c_alt = await client.get(alt_url, allowed_hosts=hosts, min_interval=min_interval, budget=budget)
                        grid_listings.extend(
                            parse_fiyatgetir_category_html(
                                c_alt.text,
                                base=base,
                                page_url=c_alt.final_url,
                                source=source,
                                retrieved_at=c_alt.retrieved_at,
                                category_hint=step.category,
                            )
                        )
                        c_res = c_alt
                        cat_url = alt_url
                if (
                    step.max_pages >= 2
                    and grid_listings
                    and len(grid_listings) < step.max_products
                    and not (brand_hint and sum(1 for p in suggest_products if _matches_brand(p, brand_hint)) >= 4)
                    and _PAGE2_RE.search(c_res.text)
                ):
                    page2_url = f"{cat_url.split('?')[0]}?page=2"
                    if await client.can_fetch(page2_url, allowed_hosts=hosts):
                        p2_res = await client.get(page2_url, allowed_hosts=hosts, min_interval=min_interval, budget=budget)
                        grid_listings.extend(
                            parse_fiyatgetir_category_html(
                                p2_res.text,
                                base=base,
                                page_url=p2_res.final_url,
                                source=source,
                                retrieved_at=p2_res.retrieved_at,
                                category_hint=step.category,
                            )
                        )
            except AccessRestrictedError:
                raise
            except (BudgetExceededError, RobotsDisallowedError, NetworkFetchError) as exc:
                notes.append(f"Category page fetch skipped ({cat_path}): {exc}")

        # 3. Combine grid + SearchSuggest (grid wins on URL collisions because it already carries seller info;
        #    brand-matching items are inserted first so generic grid rows never crowd out requested brands).
        by_url: dict[str, RawProductListing] = {}
        if brand_hint:
            for item in grid_listings:
                if _matches_brand(item, brand_hint):
                    by_url.setdefault(item.url, item)
            for item in suggest_products:
                if _matches_brand(item, brand_hint):
                    by_url.setdefault(item.url, item)
        for item in grid_listings:
            by_url.setdefault(item.url, item)
        if len(by_url) < step.max_products:
            for item in suggest_products:
                if item.url not in by_url:
                    by_url[item.url] = item

        combined = list(by_url.values())
        if not combined:
            notes.append("Fiyatgetir returned no extractable product listings for this query.")
            return [], notes

        if step.detail_limit > 0:
            ranked = rank_listings_for_brief(
                combined,
                step.filters.get("budget_try"),
                step.filters.get("min_screen_inches"),
                step.queries,
                len(combined),
            )
            # Prioritize brand matches, then items missing retailer attribution (SearchSuggest rows).
            ranked.sort(key=lambda it: (
                0 if _matches_brand(it, brand_hint) else 1,
                0 if not any(o.seller for o in it.offers) else 1,
            ))
            unattributed_count = sum(1 for it in ranked if not any(o.seller for o in it.offers))
            enrich_target = max(step.detail_limit, min(unattributed_count, 8))
            for item in ranked[:enrich_target]:
                if not item.url or "/p/" not in item.url:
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
                detail = parse_fiyatgetir_detail_html(
                    d_res.text,
                    base=base,
                    page_url=d_res.final_url,
                    source=source,
                    retrieved_at=d_res.retrieved_at,
                    fallback=item,
                )
                if detail:
                    by_url[item.url] = detail

        final = rank_listings_for_brief(
            list(by_url.values()),
            step.filters.get("budget_try"),
            step.filters.get("min_screen_inches"),
            step.queries,
            len(by_url),
        )
        # Keep brand matches and seller-attributed items ahead of unrelated/un-enriched stubs before capping.
        final.sort(key=lambda it: (
            0 if (not brand_hint or _matches_brand(it, brand_hint)) else 1,
            0 if any(o.seller for o in it.offers) else 1,
        ))
        selected = final[: step.max_products]
        redir_notes = await _resolve_listing_offers(client, selected, budget=budget, max_offers_per_product=3)
        notes.extend(redir_notes)
        return selected, notes

    async def enrich_url(
        self,
        client: ScrapingHttpClient,
        source: SourceConfigRecord,
        product_url: str,
        budget: RequestBudget,
    ) -> RawProductListing | None:
        cfg = source.config or {}
        base = source.base_url.rstrip("/")
        res = await client.get(
            product_url,
            allowed_hosts=self.allowed_hosts(source),
            min_interval=max(float(cfg.get("min_interval", 2.0)), 1.5),
            budget=budget,
        )
        detail = parse_fiyatgetir_detail_html(
            res.text,
            base=base,
            page_url=res.final_url,
            source=source,
            retrieved_at=res.retrieved_at,
        )
        if detail:
            await _resolve_listing_offers(client, [detail], budget=budget, max_offers_per_product=3)
        return detail

    async def test_connection(
        self,
        client: ScrapingHttpClient,
        source: SourceConfigRecord,
        category: str = "mechanical keyboard",
        query: str | None = None,
    ) -> dict[str, Any]:
        eff_cat = "mechanical keyboard" if (not query and category in ("", "other", "television")) else category
        eff_q = query or ("mekanik klavye" if eff_cat == "mechanical keyboard" else eff_cat)
        cat_path = _resolve_default_path(eff_cat, [eff_q], DEFAULT_CATEGORY_PATHS)
        step = SourcePlanStep(
            source_key=source.key,
            adapter=self.meta.key,
            method="keyword_search",
            scraping_strategy="site_specific",
            category=eff_cat,
            paths=[cat_path] if cat_path else [],
            queries=[eff_q],
            max_pages=1,
            max_products=10,
            detail_limit=2,
        )
        listings, notes = await self.discover(client, source, step, RequestBudget(14))
        meta = client.last_fetch_meta
        return {
            "ok": len(listings) > 0,
            "status": "operational" if listings else "error",
            "robots_allowed": True,
            "url": meta.get("final_url") or source.base_url,
            "http_status": meta.get("status"),
            "listings_found": len(listings),
            "sample_products": [
                {
                    "name": x.name,
                    "brand": x.brand,
                    "price": min((o.price for o in x.offers if o.price), default=None),
                    "seller": next((o.seller for o in x.offers if o.seller), None),
                    "url": x.url,
                    "specs_count": len(x.specs),
                }
                for x in listings[:5]
            ],
            "error": None if listings else ("; ".join(notes) or "No product listings extracted from Fiyatgetir."),
        }
