"""Amazon Türkiye adapter: official Creators API v1 (when credentials exist) and robots-compliant
public HTML site-specific search/filter/detail extraction (www.amazon.com.tr)."""

from __future__ import annotations

import html as html_lib
import os
import re
import time
from typing import Any
from urllib.parse import quote_plus, urljoin, urlparse

from ...research_models import Brief
from ..filters import apply_discovered_filters, discover_page_filters
from ..html_parse import extract_jsonld_objects, parse_price_try, strip_shipping_and_installment_text
from ..http import (
    AccessRestrictedError,
    BudgetExceededError,
    CredentialsMissingError,
    NetworkFetchError,
    RequestBudget,
    RobotsDisallowedError,
    ScrapingHttpClient,
)
from ..models import RawOffer, RawProductListing, RawSpec, SourcePlanStep
from .amazon_reviews import extract_cards, parse_rating
from ..amazon_identity import product_asin
from .base import (
    AdapterMetadata,
    SourceConfigRecord,
    extract_html_table_specs,
    extract_key_value_text_specs,
    listing_from_product_dict,
    rank_listings_for_brief,
)

DEFAULT_TOKEN_URL = "https://api.amazon.co.uk/auth/o2/token"
DEFAULT_API_URL = "https://creatorsapi.amazon/catalog/v1/searchItems"
DEFAULT_SCOPE = "creatorsapi::default"

_RESOURCES = [
    "itemInfo.title",
    "itemInfo.byLineInfo",
    "itemInfo.features",
    "itemInfo.manufactureInfo",
    "itemInfo.technicalInfo",
    "itemInfo.productInfo",
    "images.primary.large",
    "offersV2.listings.price",
    "offersV2.listings.merchantInfo",
    "offersV2.listings.availability",
]


def _display_val(obj: Any) -> str | None:
    if isinstance(obj, dict):
        v = obj.get("displayValue")
        if v is None:
            return None
        unit = obj.get("unit")
        return f"{v} {unit}".strip() if unit and str(unit) not in str(v) else str(v)
    return str(obj) if obj is not None else None


def _parse_creators_item(item: dict[str, Any], *, source: SourceConfigRecord, retrieved_at: Any) -> RawProductListing | None:
    info = item.get("itemInfo") or {}
    title = _display_val(info.get("title"))
    detail_url = item.get("detailPageURL")
    if not title or not isinstance(detail_url, str) or not detail_url.startswith("http"):
        return None
    byline = info.get("byLineInfo") or {}
    brand = _display_val(byline.get("brand")) or _display_val(byline.get("manufacturer"))
    mfg = info.get("manufactureInfo") or {}
    model = _display_val(mfg.get("model")) or _display_val(mfg.get("itemPartNumber")) or item.get("asin")

    primary = (item.get("images") or {}).get("primary") or {}
    img_url = ((primary.get("large") or primary.get("medium") or {}) if isinstance(primary, dict) else {}).get("url")

    specs: list[RawSpec] = []
    tech = info.get("technicalInfo") or {}
    if isinstance(tech, dict):
        for k, v in tech.items():
            dv = _display_val(v)
            if dv:
                specs.append(RawSpec(label=str(k), value=dv, origin="api"))
    prod_info = info.get("productInfo") or {}
    if isinstance(prod_info, dict):
        for k in ("color", "size"):
            dv = _display_val(prod_info.get(k))
            if dv:
                specs.append(RawSpec(label=k.capitalize(), value=dv, origin="api"))

    features = info.get("features") or {}
    lines = features.get("displayValues") if isinstance(features, dict) else []
    desc = "\n".join(str(x) for x in lines) if isinstance(lines, list) else None
    if desc:
        specs.extend(extract_key_value_text_specs(desc))

    offers: list[RawOffer] = []
    for entry in (item.get("offersV2") or {}).get("listings") or []:
        if not isinstance(entry, dict):
            continue
        p_info = entry.get("price") or {}
        money = p_info.get("money") if isinstance(p_info.get("money"), dict) else p_info
        price = parse_price_try((money or {}).get("amount"))
        if price is None:
            continue
        currency = str((money or {}).get("currency") or "TRY").upper()
        merchant = (entry.get("merchantInfo") or {}).get("name") or "Amazon.com.tr"
        avail = (entry.get("availability") or {}).get("type") or (entry.get("availability") or {}).get("message")
        offers.append(RawOffer(price=price, currency=currency, seller=str(merchant), url=detail_url, availability=str(avail) if avail else None))

    return RawProductListing(
        source_key=source.key,
        source_name=source.name,
        name=title.strip(),
        url=detail_url,
        page_url=detail_url,
        image_url=img_url if isinstance(img_url, str) else None,
        brand=brand.strip() if brand else None,
        model_code=model.strip() if model else None,
        description=desc,
        specs=specs,
        offers=offers,
        retrieved_at=retrieved_at,
        detail_level="detail",
        aggregator=False,
    )


_AMAZON_BLOCK_RE = re.compile(r"validatecaptcha|api-services-support@amazon|robot check|automated access to amazon data", re.I)
_ASIN_SPLIT_RE = re.compile(r'<div[^>]+data-asin="([A-Z0-9]{10})"[^>]*data-component-type="s-search-result"[^>]*>', re.I)
_ASIN_SPLIT_ALT_RE = re.compile(r'<div[^>]+data-component-type="s-search-result"[^>]*data-asin="([A-Z0-9]{10})"[^>]*>', re.I)
_H2_RE = re.compile(r"<h2[^>]*>(.*?)</h2>", re.I | re.S)
_OFFSCREEN_PRICE_RE = re.compile(r'<span[^>]+class="[^"]*a-offscreen[^"]*"[^>]*>(.*?)</span>', re.I | re.S)
_STRIKE_PRICE_RE = re.compile(r'data-a-strike="true"[^>]*>.*?<span[^>]+class="[^"]*a-offscreen[^"]*"[^>]*>(.*?)</span>', re.I | re.S)
_DP_LINK_RE = re.compile(r'href="([^"]*/dp/([A-Z0-9]{10})[^"]*)"', re.I)
_S_IMG_RE = re.compile(r'<img[^>]+class="[^"]*s-image[^"]*"[^>]+src="([^"]+)"', re.I)
_TAG_RE = re.compile(r"<[^>]+>")
_AVAIL_RE = re.compile(r'id="availability"[^>]*>(.*?)</div>', re.I | re.S)
_BULLETS_RE = re.compile(r'id="feature-bullets"[^>]*>(.*?)</div>', re.I | re.S)
_LI_RE = re.compile(r"<li[^>]*>(.*?)</li>", re.I | re.S)
_PO_ROW_RE = re.compile(r'<tr[^>]+class="[^"]*po-[^"]*"[^>]*>(.*?)</tr>', re.I | re.S)
_TD_RE = re.compile(r"<td[^>]*>(.*?)</td>", re.I | re.S)
_DETAIL_BULLET_RE = re.compile(r'id="detailBullets_feature_div"[^>]*>(.*?)</div>', re.I | re.S)
_VAR_SPAN_RE = re.compile(r'id="variation_(?:color|size|style)_name"[^>]*>.*?<span[^>]+class="[^"]*selection[^"]*"[^>]*>(.*?)</span>', re.I | re.S)
_ACR_POPOVER_RE = re.compile(r'id="acrPopover"[^>]*title="([^"]+)"', re.I)
_RATING_OUT_OF_RE = re.compile(r'data-hook="rating-out-of-text"[^>]*>(.*?)</span>', re.I | re.S)
_ACR_COUNT_RE = re.compile(r'id="acrCustomerReviewText"[^>]*>(.*?)</span>', re.I | re.S)
_CARD_RATING_RE = re.compile(r'class="a-icon-alt">([^<]*(?:üzerinden|out of)[^<]*)<', re.I)
_CARD_COUNT_RE = re.compile(r'aria-label="([\d.,]+)\s+(?:derecelendirme|ratings?|yorumlar?)"', re.I)


def _parse_amazon_review_count(raw_text: str | None) -> int | None:
    if not raw_text:
        return None
    digits = re.sub(r"\D", "", _clean_text(raw_text))
    if not digits:
        return None
    val = int(digits)
    return val if val >= 0 else None


def _clean_text(fragment: str) -> str:
    return " ".join(html_lib.unescape(_TAG_RE.sub(" ", fragment)).split())


def _is_amazon_blocked(raw_html: str) -> bool:
    return bool(_AMAZON_BLOCK_RE.search(raw_html[:30_000])) and "s-search-result" not in raw_html[:200_000]


def _extract_amazon_search_cards(raw_html: str, *, page_url: str, source: SourceConfigRecord, retrieved_at: Any) -> list[RawProductListing]:
    base = "https://www.amazon.com.tr"
    matches = list(_ASIN_SPLIT_RE.finditer(raw_html))
    if not matches:
        matches = list(_ASIN_SPLIT_ALT_RE.finditer(raw_html))
    out: list[RawProductListing] = []
    seen: set[str] = set()
    for idx, m in enumerate(matches):
        asin = m.group(1).upper()
        if asin in seen:
            continue
        start = m.start()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else min(len(raw_html), start + 18_000)
        chunk = raw_html[start:end]

        h2_m = _H2_RE.search(chunk)
        title = _clean_text(h2_m.group(1)) if h2_m else ""
        if len(title) < 4:
            continue
        link_m = _DP_LINK_RE.search(chunk)
        raw_href = html_lib.unescape(link_m.group(1)) if link_m else f"/dp/{asin}"
        # Canonicalize clean /dp/<ASIN> URL without tracking query parameters or sponsored redirect hops.
        dp_url = f"{base}/dp/{asin}"
        if link_m and link_m[2].upper() == asin and "/sspa/click" not in raw_href:
            path_part = urlparse(urljoin(base, raw_href)).path
            dp_url = f"{base}{path_part}"

        img_m = _S_IMG_RE.search(chunk)
        img_url = html_lib.unescape(img_m.group(1)) if img_m else None

        strike_m = _STRIKE_PRICE_RE.search(chunk)
        original_price = parse_price_try(_clean_text(strike_m.group(1))) if strike_m else None

        prices: list[float] = []
        for pm in _OFFSCREEN_PRICE_RE.finditer(chunk):
            txt = strip_shipping_and_installment_text(_clean_text(pm.group(1)))
            if "TL" in txt or "TRY" in txt or "₺" in txt:
                p = parse_price_try(txt)
                if p and p >= 5:
                    prices.append(p)
        current_price = None
        if prices:
            if original_price and len(prices) >= 2:
                non_strike = [p for p in prices if abs(p - original_price) > 0.01]
                current_price = non_strike[0] if non_strike else prices[0]
            else:
                current_price = prices[0]
        if original_price and current_price and original_price <= current_price:
            original_price = None

        brand_guess = title.split()[0] if title.split() and len(title.split()[0]) >= 2 else None
        offers: list[RawOffer] = []
        if current_price is not None:
            offers.append(
                RawOffer(
                    price=current_price,
                    original_price=original_price,
                    currency="TRY",
                    seller="Amazon.com.tr",
                    url=dp_url,
                )
            )
        rating = _CARD_RATING_RE.search(chunk)
        count = _CARD_COUNT_RE.search(chunk)
        seen.add(asin)
        out.append(
            RawProductListing(
                source_key=source.key,
                source_name=source.name,
                name=title[:240],
                url=dp_url,
                page_url=page_url,
                image_url=img_url,
                brand=brand_guess,
                model_code=asin,
                average_rating=parse_rating(rating[1]) if rating else None,
                review_count=_parse_amazon_review_count(count[1]) if count else None,
                offers=offers,
                retrieved_at=retrieved_at,
                detail_level="listing",
                aggregator=False,
            )
        )
    return out


def _enrich_amazon_detail(item: RawProductListing, raw_html: str, final_url: str, retrieved_at: Any) -> RawProductListing:
    specs: list[RawSpec] = list(item.specs)
    seen_sp = {(s.label.casefold(), s.value.casefold()) for s in specs}

    def add_spec(label: str, val: str, origin: str = "structured") -> None:
        l = label.strip(" :\n\t•-")
        v = val.strip(" :\n\t")
        if 1 < len(l) <= 60 and 0 < len(v) <= 160 and (l.casefold(), v.casefold()) not in seen_sp:
            seen_sp.add((l.casefold(), v.casefold()))
            specs.append(RawSpec(label=l, value=v, origin="structured" if origin == "structured" else "description_text"))

    # Product overview rows (tr.po-*)
    for row_m in _PO_ROW_RE.finditer(raw_html):
        tds = _TD_RE.findall(row_m.group(1))
        if len(tds) >= 2:
            add_spec(_clean_text(tds[0]), _clean_text(tds[1]), "structured")

    # Technical spec tables
    for k, v in [(s.label, s.value) for s in extract_html_table_specs(raw_html)]:
        k_low = k.casefold()
        if (
            len(k) <= 50
            and "müşteri yorum" not in k_low
            and "en çok satan" not in k_low
            and "dönem" not in k_low
            and "aylık tutar" not in k_low
            and "taksit" not in k_low
            and not re.match(r"^\d+\s*x\s*ay", k_low)
        ):
            add_spec(k, v, "structured")

    # Detail bullets
    db_m = _DETAIL_BULLET_RE.search(raw_html)
    if db_m:
        for li in _LI_RE.findall(db_m.group(1)):
            txt = _clean_text(li)
            if ":" in txt:
                k, _, v = txt.partition(":")
                if 1 < len(k.strip()) <= 50 and v.strip():
                    add_spec(k, v, "structured")

    # Feature bullets -> description
    desc = item.description
    b_m = _BULLETS_RE.search(raw_html)
    if b_m:
        bullets = [_clean_text(li) for li in _LI_RE.findall(b_m.group(1))]
        bullets = [b for b in bullets if len(b) >= 4][:6]
        if bullets:
            desc = " | ".join(bullets)
            for sp in extract_key_value_text_specs("\n".join(bullets)):
                add_spec(sp.label, sp.value, "description_text")

    avail = item.availability
    av_m = _AVAIL_RE.search(raw_html)
    if av_m:
        av_txt = _clean_text(av_m.group(1))
        if av_txt:
            avail = av_txt[:120]

    variants = list(item.variants)
    for vm in _VAR_SPAN_RE.finditer(raw_html):
        vt = _clean_text(vm.group(1))
        if vt and vt not in variants:
            variants.append(vt)

    # Extract publicly accessible aggregate rating & review count (no auth bypass).
    avg_rating = item.average_rating
    acr_m = _ACR_POPOVER_RE.search(raw_html) or _RATING_OUT_OF_RE.search(raw_html)
    if acr_m:
        parsed_avg = parse_rating(_clean_text(acr_m.group(1)))
        if parsed_avg is not None:
            avg_rating = parsed_avg
    rev_count = item.review_count
    cnt_m = _ACR_COUNT_RE.search(raw_html)
    if cnt_m:
        parsed_cnt = _parse_amazon_review_count(cnt_m.group(1))
        if parsed_cnt is not None:
            rev_count = parsed_cnt

    reviews = list(item.reviews)
    if item.model_code and product_asin(final_url) == item.model_code:
        reviews.extend(extract_cards(raw_html, final_url, item.model_code, variants))
        if not reviews:
            for obj in extract_jsonld_objects(raw_html):
                if obj.get("@type") != "Product" or (obj.get("asin") or obj.get("sku") or obj.get("model")) != item.model_code:
                    continue
                # Bind citations to the checked page, never a recommended product URL.
                listing = listing_from_product_dict(
                    {**obj, "url": final_url, "model": item.model_code, "name": item.name},
                    source_key=item.source_key, source_name=item.source_name,
                    page_url=final_url, retrieved_at=retrieved_at,
                )
                if listing and listing.reviews:
                    reviews.extend(listing.reviews)
                    break

    offers = list(item.offers)
    if not offers:
        pm = _OFFSCREEN_PRICE_RE.search(raw_html)
        if pm:
            p = parse_price_try(_clean_text(pm.group(1)))
            if p and p >= 5:
                offers.append(RawOffer(price=p, currency="TRY", seller="Amazon.com.tr", url=final_url, availability=avail))
    elif avail and not offers[0].availability:
        offers[0] = offers[0].model_copy(update={"availability": avail})

    return item.model_copy(
        update={
            "page_url": final_url,
            "retrieved_at": retrieved_at,
            "description": desc,
            "specs": specs,
            "offers": offers,
            "reviews": reviews,
            "average_rating": avg_rating,
            "review_count": rev_count if rev_count is not None else (len(reviews) if reviews else None),
            "availability": avail,
            "variants": variants[:20],
            "detail_level": "detail",
        }
    )


class AmazonTrAdapter:
    meta = AdapterMetadata(
        key="amazon_tr",
        name="Amazon Türkiye",
        description="Uses official Creators API v1 when credentials are configured, or robots-compliant public HTML search/filter/detail extraction.",
        access_method="structured_html",
        supports_categories=["*"],
        supports_keyword_search=True,
        requires_credentials=False,
        default_config={"marketplace": "www.amazon.com.tr", "max_queries": 1, "min_interval": 3.5, "detail_limit": 3},
    )

    def __init__(self) -> None:
        self._token: str | None = None
        self._token_expires_at: float = 0.0

    def _creds(self, source: SourceConfigRecord) -> tuple[str, str, str]:
        cid = os.environ.get("DECIMATE_AMAZON_CREATORS_CREDENTIAL_ID", "").strip()
        csec = os.environ.get("DECIMATE_AMAZON_CREATORS_CREDENTIAL_SECRET", "").strip()
        ptag = ((source.config or {}).get("partner_tag") or os.environ.get("DECIMATE_AMAZON_PARTNER_TAG", "")).strip()
        return cid, csec, ptag

    def _has_api_creds(self, source: SourceConfigRecord) -> bool:
        cid, csec, ptag = self._creds(source)
        return bool(cid and csec and ptag)

    def allowed_hosts(self, source: SourceConfigRecord) -> set[str]:
        base_host = (urlparse(source.base_url).hostname or "www.amazon.com.tr").lower()
        return {base_host, "www.amazon.com.tr", "amazon.com.tr", "api.amazon.co.uk", "creatorsapi.amazon"}

    def credentials_status(self, source: SourceConfigRecord) -> tuple[bool, str | None]:
        # Public HTML search (/s?k=...) is permitted by amazon.com.tr/robots.txt when Creators API credentials are absent.
        return True, None

    def plan_step(
        self,
        source: SourceConfigRecord,
        brief: Brief,
        queries: list[str],
        detail_limit: int,
    ) -> SourcePlanStep | None:
        cfg = source.config or {}
        if self._has_api_creds(source):
            max_q = max(1, min(int(cfg.get("max_queries", 2)), 3))
            filters: dict[str, Any] = {}
            if brief.budget_try is not None:
                filters["maxPrice"] = int(brief.budget_try * 100)
            return SourcePlanStep(
                source_key=source.key,
                adapter=self.meta.key,
                method="api_search",
                scraping_strategy="official_api",
                category=brief.category,
                queries=queries[:max_q] or [brief.category],
                filters=filters,
                detail_limit=detail_limit,
            )
        d_limit = max(1, min(int(cfg.get("detail_limit", 3)), detail_limit, 4))
        html_filters: dict[str, Any] = {
            "budget_try": brief.budget_try,
            "min_budget_try": brief.min_budget_try,
            "min_screen_inches": brief.min_screen_inches,
            "requirements": [
                {"name": r.name, "value": r.value, "required": r.required, "comparison": r.comparison}
                for r in brief.requirements
            ],
        }
        return SourcePlanStep(
            source_key=source.key,
            adapter=self.meta.key,
            method="keyword_search",
            scraping_strategy="site_specific",
            category=brief.category,
            queries=queries[:1] or [brief.category],
            filters=html_filters,
            max_pages=1,
            detail_limit=d_limit,
        )

    async def _bearer(self, client: ScrapingHttpClient, hosts: set[str], cid: str, csec: str) -> str:
        now_ts = time.monotonic()
        if self._token and now_ts < self._token_expires_at - 60:
            return self._token
        token_url = os.environ.get("DECIMATE_AMAZON_CREATORS_TOKEN_URL", DEFAULT_TOKEN_URL)
        scope = os.environ.get("DECIMATE_AMAZON_CREATORS_SCOPE", DEFAULT_SCOPE)
        tok_hosts = hosts | {(urlparse(token_url).hostname or "").lower()}
        data = await client.post_form(
            token_url,
            {"grant_type": "client_credentials", "client_id": cid, "client_secret": csec, "scope": scope},
            allowed_hosts=tok_hosts,
        )
        tok = data.get("access_token")
        if not isinstance(tok, str) or not tok:
            raise CredentialsMissingError("Amazon OAuth endpoint did not return access_token.")
        self._token = tok
        self._token_expires_at = now_ts + int(data.get("expires_in") or 3600)
        return tok

    async def _collect_review_pages(
        self, client: ScrapingHttpClient, items: list[RawProductListing],
        budget: RequestBudget, min_interval: float, notes: list[str],
    ) -> None:
        # Only after the detail pass, so optional reviews cannot consume its budget.
        for item in items:
            asin = product_asin(item.page_url)
            if not asin or item.reviews or item.review_count == 0:
                continue
            if item.review_count is None and item.average_rating is None:
                continue
            url = f"https://www.amazon.com.tr/product-reviews/{asin}"
            try:
                page = await client.get(url, allowed_hosts={"www.amazon.com.tr", "amazon.com.tr"},
                                        min_interval=min_interval, budget=budget)
            except (AccessRestrictedError, RobotsDisallowedError, BudgetExceededError) as exc:
                notes.append(f"review_pages_stopped:{asin}:{exc.kind}")
                break
            except NetworkFetchError as exc:
                notes.append(f"review_page_unavailable:{asin}:{exc.status or exc.kind}")
                continue
            if _is_amazon_blocked(page.text) or "/ap/signin" in page.final_url:
                notes.append(f"review_pages_stopped:{asin}:access_restricted")
                break
            if product_asin(page.final_url) != asin:
                notes.append(f"review_page_mismatch:{asin}")
                continue
            item.reviews = extract_cards(page.text, page.final_url, asin, item.variants)
            for review in item.reviews:
                review.checked_at = page.retrieved_at
            if not item.reviews:
                notes.append(f"no_public_review_text:{asin}")

    async def _discover_html(
        self,
        client: ScrapingHttpClient,
        source: SourceConfigRecord,
        step: SourcePlanStep,
        budget: RequestBudget,
    ) -> tuple[list[RawProductListing], list[str]]:
        cfg = source.config or {}
        min_interval = max(float(cfg.get("min_interval", 3.5)), 2.5)
        hosts = self.allowed_hosts(source)
        base = source.base_url.rstrip("/")
        clean_query = (step.queries[0] if step.queries else step.category).strip()
        search_url = f"{base}/s?k={quote_plus(clean_query)}"
        notes: list[str] = []

        # Stage 1: Search
        res = await client.get(search_url, allowed_hosts=hosts, min_interval=min_interval, budget=budget)
        if _is_amazon_blocked(res.text):
            raise AccessRestrictedError("Amazon Türkiye returned a CAPTCHA / automated-access challenge.", res.final_url, res.status, stage="search")

        active_html = res.text
        active_url = res.final_url
        retrieved_at = res.retrieved_at

        # Stage 2: Dynamic filter discovery & application on #s-refinements
        if step.filters.get("requirements") or step.filters.get("budget_try") or step.filters.get("min_budget_try"):
            groups = discover_page_filters(active_html, active_url)

            def _allow_amazon(url: str) -> bool:
                return urlparse(url).hostname in hosts

            f_res = apply_discovered_filters(step.filters, groups, active_url, allow_url=_allow_amazon)
            for af in f_res.applied_filters:
                notes.append(f"applied_filter:{af}")
            for uf in f_res.unsupported_filters:
                notes.append(f"unsupported_filter:{uf}")
            if f_res.filtered_url and await client.can_fetch(f_res.filtered_url, allowed_hosts=hosts):
                try:
                    filtered_res = await client.get(f_res.filtered_url, allowed_hosts=hosts, min_interval=min_interval, budget=budget)
                    if not _is_amazon_blocked(filtered_res.text):
                        active_html = filtered_res.text
                        active_url = filtered_res.final_url
                        retrieved_at = filtered_res.retrieved_at
                    else:
                        notes.append("Filtered results page presented verification challenge; using initial search results.")
                except (BudgetExceededError, RobotsDisallowedError, NetworkFetchError, AccessRestrictedError) as exc:
                    notes.append(f"Skipped filtered fetch: {exc}")

        # Stage 3: Listing extraction
        listings = _extract_amazon_search_cards(active_html, page_url=active_url, source=source, retrieved_at=retrieved_at)
        if not listings:
            notes.append("Amazon Türkiye search page returned HTTP 200 with 0 extractable product cards.")
            return [], notes

        # Stage 4: Polite detail page enrichment (/dp/<ASIN>)
        by_url = {item.url: item for item in listings}
        top = rank_listings_for_brief(
            listings,
            step.filters.get("budget_try"),
            step.filters.get("min_screen_inches"),
            step.queries,
            step.max_products,
        ) if step.detail_limit > 0 else []
        # Prefer rated products within the shortlist of relevant search hits.
        top.sort(key=lambda item: not (item.review_count or item.average_rating))
        top = top[:step.detail_limit]
        for item in top:
            if not item.url or "/dp/" not in item.url:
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
            if _is_amazon_blocked(d_res.text):
                notes.append("Detail page presented verification challenge; keeping listing results.")
                break
            if product_asin(d_res.final_url) != item.model_code:
                notes.append(f"detail_asin_mismatch:{item.model_code}")
                continue
            by_url[item.url] = _enrich_amazon_detail(item, d_res.text, d_res.final_url, d_res.retrieved_at)
        else:
            details = [by_url[item.url] for item in top if by_url[item.url].detail_level == "detail"]
            await self._collect_review_pages(client, details, budget, min_interval, notes)
        return list(by_url.values()), notes

    async def discover(
        self,
        client: ScrapingHttpClient,
        source: SourceConfigRecord,
        step: SourcePlanStep,
        budget: RequestBudget,
    ) -> tuple[list[RawProductListing], list[str]]:
        if step.method != "api_search" or not self._has_api_creds(source):
            return await self._discover_html(client, source, step, budget)
        cid, csec, ptag = self._creds(source)
        api_url = os.environ.get("DECIMATE_AMAZON_CREATORS_API_URL", DEFAULT_API_URL)
        marketplace = str((source.config or {}).get("marketplace") or "www.amazon.com.tr")
        hosts = self.allowed_hosts(source) | {(urlparse(api_url).hostname or "").lower()}
        token = await self._bearer(client, hosts, cid, csec)
        headers = {"Authorization": f"Bearer {token}", "x-marketplace": marketplace}

        listings: list[RawProductListing] = []
        seen: set[str] = set()
        for q in step.queries:
            budget.take()
            body: dict[str, Any] = {
                "keywords": q,
                "marketplace": marketplace,
                "partnerTag": ptag,
                "itemCount": 10,
                "resources": _RESOURCES,
            }
            if step.filters.get("maxPrice"):
                body["maxPrice"] = int(step.filters["maxPrice"])
            resp = await client.post_json(api_url, body, headers, allowed_hosts=hosts)
            items = ((resp.get("searchResult") or {}).get("items")) or []
            for item in items:
                if not isinstance(item, dict):
                    continue
                parsed = _parse_creators_item(item, source=source, retrieved_at=client.now())
                if parsed and parsed.url not in seen:
                    seen.add(parsed.url)
                    listings.append(parsed)
        notes = [] if listings else ["Creators API returned 0 items."]
        return listings, notes

    async def enrich_url(
        self,
        client: ScrapingHttpClient,
        source: SourceConfigRecord,
        product_url: str,
        budget: RequestBudget,
    ) -> RawProductListing | None:
        asin = product_asin(product_url)
        if not asin or "/dp/" not in product_url:
            return None
        cfg = source.config or {}
        min_interval = max(float(cfg.get("min_interval", 3.5)), 2.5)
        res = await client.get(product_url, allowed_hosts=self.allowed_hosts(source), min_interval=min_interval, budget=budget)
        if product_asin(res.final_url) != asin:
            return None
        if _is_amazon_blocked(res.text):
            raise AccessRestrictedError("Amazon Türkiye product page presented verification challenge.", res.final_url, res.status, stage="detail")
        placeholder = RawProductListing(
            source_key=source.key,
            source_name=source.name,
            name="Product",
            model_code=asin,
            url=res.final_url,
            page_url=res.final_url,
            retrieved_at=res.retrieved_at,
            aggregator=False,
        )
        enriched = _enrich_amazon_detail(placeholder, res.text, res.final_url, res.retrieved_at)
        await self._collect_review_pages(client, [enriched], budget, min_interval, [])
        return enriched if enriched.specs or enriched.offers or enriched.reviews or enriched.average_rating else None

    async def test_connection(
        self,
        client: ScrapingHttpClient,
        source: SourceConfigRecord,
        category: str = "television",
        query: str | None = None,
    ) -> dict[str, Any]:
        if self._has_api_creds(source):
            step = SourcePlanStep(
                source_key=source.key,
                adapter=self.meta.key,
                method="api_search",
                scraping_strategy="official_api",
                category=category,
                queries=[query or category],
                detail_limit=3,
            )
            listings, notes = await self.discover(client, source, step, RequestBudget(3))
            return {
                "ok": len(listings) > 0,
                "status": "operational" if listings else "error",
                "robots_allowed": True,
                "mode": "official_api",
                "url": os.environ.get("DECIMATE_AMAZON_CREATORS_API_URL", DEFAULT_API_URL),
                "listings_found": len(listings),
                "sample_products": [
                    {"name": x.name, "brand": x.brand, "price": min((o.price for o in x.offers if o.price), default=None), "url": x.url, "specs_count": len(x.specs)}
                    for x in listings[:5]
                ],
                "error": None if listings else "; ".join(notes),
            }
        step = SourcePlanStep(
            source_key=source.key,
            adapter=self.meta.key,
            method="keyword_search",
            scraping_strategy="site_specific",
            category=category,
            queries=[query or category],
            detail_limit=0,
        )
        listings, notes = await self._discover_html(client, source, step, RequestBudget(2))
        return {
            "ok": len(listings) > 0,
            "status": "operational" if listings else "error",
            "robots_allowed": True,
            "mode": "public_html",
            "http_status": client.last_fetch_meta.get("status"),
            "url": f"{source.base_url.rstrip('/')}/s?k={quote_plus(query or category)}",
            "listings_found": len(listings),
            "sample_products": [
                {"name": x.name, "brand": x.brand, "price": min((o.price for o in x.offers if o.price), default=None), "url": x.url, "specs_count": len(x.specs)}
                for x in listings[:5]
            ],
            "error": None if listings else "; ".join(notes),
        }
