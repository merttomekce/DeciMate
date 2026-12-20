"""9-stage scraping diagnostics, error classification, and strict product validation."""

from __future__ import annotations

import re
import time
from dataclasses import asdict, dataclass, field
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from .http import (
    AccessRestrictedError,
    BudgetExceededError,
    CredentialsMissingError,
    NetworkFetchError,
    RobotsDisallowedError,
)
from .models import RawProductListing

STAGE_NAMES = (
    "scraper_initialization",
    "search_request_creation",
    "search_request_execution",
    "search_result_retrieval",
    "page_rendering",
    "product_element_discovery",
    "product_information_extraction",
    "product_normalization",
    "final_result_delivery",
)

ERROR_CLASSIFICATIONS = (
    "connection_failure",
    "timeout",
    "http_access_restriction",
    "captcha_or_access_challenge",
    "javascript_rendering_problem",
    "invalid_selector",
    "changed_website_structure",
    "empty_search_results",
    "product_extraction_failure",
    "product_normalization_failure",
    "integration_failure",
)

_SECRET_PARAM_RE = re.compile(r"(?:key|token|secret|auth|password|cookie|session|sig)", re.I)
_CHALLENGE_TEXT_RE = re.compile(
    r"g[üu]venlik do[ğg]rulamas|validatecaptcha|verify you are (?:a )?human|cf-chl|"
    r"are you a robot|robot check|px-captcha|datadome|automated access to amazon|"
    r"api-services-support@amazon|unusual traffic",
    re.I,
)
_EMPTY_RESULTS_RE = re.compile(
    r"sonu[çc] bulunamad[ıi]|ürün bulunamad[ıi]|urun bulunamadi|no results found|"
    r"did not match any products|0 sonuç|arama sonucu yok",
    re.I,
)
_JS_SHELL_RE = re.compile(r'<div[^>]+id=["\'](?:root|app|__next)["\'][^>]*>\s*</div>', re.I)
_TAG_RE = re.compile(r"<[^>]+>")
_INVALID_NAMES = {
    "product", "ürün", "urun", "item", "anasayfa", "home", "sepet", "cart",
    "giriş", "giris", "login", "kategoriler", "categories", "iletişim", "contact",
}
_INVALID_URL_PATHS = ("/login", "/signin", "/giris", "/cart", "/sepet", "/checkout", "/account", "/hesabim")
_PURE_PRICE_NAME_RE = re.compile(r"^[\d.,\s₺]+(?:tl|try)?$", re.I)


def redact_url(url: str | None) -> str | None:
    """Strip any credential-bearing query parameters before recording URLs in diagnostics."""
    if not url:
        return None
    try:
        parsed = urlparse(url)
        if not parsed.query:
            return url
        cleaned = [
            (k, "[REDACTED]" if _SECRET_PARAM_RE.search(k) else v)
            for k, v in parse_qsl(parsed.query, keep_blank_values=True)
        ]
        return urlunparse(parsed._replace(query=urlencode(cleaned), fragment=""))
    except ValueError:
        return url


def is_js_only_shell(raw_html: str) -> bool:
    if not raw_html or "ld+json" in raw_html or "__NEXT_DATA__" in raw_html:
        return False
    if not _JS_SHELL_RE.search(raw_html):
        return False
    visible = " ".join(_TAG_RE.sub(" ", re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw_html, flags=re.I | re.S)).split())
    return len(visible) < 250


def classify_scraping_exception(
    exc: BaseException | None,
    *,
    http_status: int | None = None,
    html_sample: str = "",
) -> tuple[str, str]:
    """Return (error_classification, exact_failure_reason) without ever reducing to bare 'Fail'."""
    if exc is None:
        if html_sample and _CHALLENGE_TEXT_RE.search(html_sample[:30_000]):
            return "captcha_or_access_challenge", "Page body contains CAPTCHA or anti-bot verification challenge."
        if html_sample and is_js_only_shell(html_sample):
            return "javascript_rendering_problem", "Page returned a JavaScript-only app shell without server-rendered product HTML or JSON-LD."
        if html_sample and _EMPTY_RESULTS_RE.search(html_sample[:60_000]):
            return "empty_search_results", "Target site responded HTTP 200 indicating zero matching results for this query."
        if html_sample:
            return "changed_website_structure", "Page responded HTTP 200 with HTML content, but no product selectors or JSON-LD matched."
        return "empty_search_results", "No valid product records extracted."

    raw_msg = getattr(exc, "message", None) or f"{type(exc).__name__}: {exc}"
    status = http_status if http_status is not None else getattr(exc, "status", None)

    if isinstance(exc, AccessRestrictedError):
        if _CHALLENGE_TEXT_RE.search(raw_msg) or _CHALLENGE_TEXT_RE.search(html_sample[:30_000]):
            return "captcha_or_access_challenge", raw_msg
        if status in (401, 403, 410, 429, 503):
            return "http_access_restriction", raw_msg
        return "http_access_restriction", raw_msg

    if isinstance(exc, RobotsDisallowedError):
        return "http_access_restriction", raw_msg

    if isinstance(exc, CredentialsMissingError):
        return "http_access_restriction", raw_msg

    if isinstance(exc, BudgetExceededError):
        return "timeout", raw_msg

    if isinstance(exc, NetworkFetchError):
        if getattr(exc, "kind", "") == "timeout" or "timeout" in raw_msg.casefold():
            return "timeout", raw_msg
        if status in (401, 403, 429):
            return "http_access_restriction", raw_msg
        return "connection_failure", raw_msg

    if "timeout" in raw_msg.casefold():
        return "timeout", raw_msg
    return "product_extraction_failure", raw_msg


def validate_raw_listings(
    listings: list[RawProductListing],
    *,
    require_price_or_detail: bool = False,
) -> tuple[list[RawProductListing], list[dict[str, str]]]:
    """Validate raw extracted listings before normalization, recording exact rejection reasons."""
    valid: list[RawProductListing] = []
    rejected: list[dict[str, str]] = []
    seen_urls: set[str] = set()

    for item in listings:
        name = " ".join((item.name or "").split())
        url = (item.url or "").strip()
        if len(name) < 4 or name.casefold() in _INVALID_NAMES or _PURE_PRICE_NAME_RE.fullmatch(name):
            rejected.append({"name": name[:80], "url": redact_url(url) or "", "reason": "meaningless_or_empty_name"})
            continue
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            rejected.append({"name": name[:80], "url": redact_url(url) or "", "reason": "invalid_url"})
            continue
        path_lower = (parsed.path or "/").rstrip("/").casefold()
        if not path_lower or any(path_lower.startswith(bad) for bad in _INVALID_URL_PATHS):
            rejected.append({"name": name[:80], "url": redact_url(url) or "", "reason": "non_product_url_path"})
            continue
        if url in seen_urls:
            rejected.append({"name": name[:80], "url": redact_url(url) or "", "reason": "duplicate_url"})
            continue

        # Clean invalid/zero offers without discarding products whose price is simply unavailable
        clean_offers = [
            off for off in item.offers
            if off.price is not None and 0 < float(off.price) < 100_000_000
        ]
        cleaned_item = item if len(clean_offers) == len(item.offers) else item.model_copy(update={"offers": clean_offers})

        if require_price_or_detail and not cleaned_item.offers and not cleaned_item.specs and not cleaned_item.description and cleaned_item.detail_level != "detail":
            rejected.append({"name": name[:80], "url": redact_url(url) or "", "reason": "unenriched_stub_without_price_or_specs"})
            continue

        seen_urls.add(url)
        valid.append(cleaned_item)

    return valid, rejected


@dataclass
class StageRecord:
    stage: str
    website_name: str
    source_key: str
    search_query: str
    scraper_type: str  # generic | site_specific | official_api
    request_url: str | None = None
    http_status: int | None = None
    content_type: str | None = None
    expected_content_found: bool | None = None
    results_discovered: int = 0
    products_extracted: int = 0
    products_normalized: int = 0
    error_classification: str | None = None
    failure_reason: str | None = None
    elapsed_ms: int = 0


@dataclass
class ScrapeDiagnosticsTracker:
    website_name: str
    source_key: str
    search_query: str
    scraper_type: str
    stages: list[StageRecord] = field(default_factory=list)
    _t0: float = field(default_factory=time.monotonic)

    def record(
        self,
        stage: str,
        *,
        request_url: str | None = None,
        http_status: int | None = None,
        content_type: str | None = None,
        expected_content_found: bool | None = None,
        results_discovered: int = 0,
        products_extracted: int = 0,
        products_normalized: int = 0,
        error_classification: str | None = None,
        failure_reason: str | None = None,
        elapsed_ms: int | None = None,
    ) -> None:
        ms = elapsed_ms if elapsed_ms is not None else max(0, int((time.monotonic() - self._t0) * 1000))
        self.stages.append(
            StageRecord(
                stage=stage,
                website_name=self.website_name,
                source_key=self.source_key,
                search_query=self.search_query,
                scraper_type=self.scraper_type,
                request_url=redact_url(request_url),
                http_status=http_status,
                content_type=content_type,
                expected_content_found=expected_content_found,
                results_discovered=results_discovered,
                products_extracted=products_extracted,
                products_normalized=products_normalized,
                error_classification=error_classification,
                failure_reason=failure_reason[:500] if failure_reason else None,
                elapsed_ms=ms,
            )
        )

    def to_list(self) -> list[dict[str, Any]]:
        return [asdict(s) for s in self.stages]

    def failure_summary(self) -> tuple[str | None, str | None, str | None]:
        for rec in self.stages:
            if rec.error_classification:
                return rec.stage, rec.error_classification, rec.failure_reason
        return None, None, None
