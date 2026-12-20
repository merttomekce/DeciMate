"""Safe redirect resolution and retailer product URL verification."""

from __future__ import annotations

import asyncio
import html as html_lib
import re
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlparse

import httpx

from .http import RequestBudget, ScrapingHttpClient, NetworkFetchError, validate_public_url

COMPARISON_HOSTS: frozenset[str] = frozenset({
    "akakce.com", "www.akakce.com",
    "fiyatgetir.com", "www.fiyatgetir.com",
})

INTERMEDIATE_REDIRECT_HOSTS: frozenset[str] = frozenset({
    "akakce.go.link", "go.link", "ty.gl", "app.hb.biz",
    "ad.admitad.com", "clk.tradedoubler.com", "prf.hn",
})

INVALID_RETAILER_HOST_RE = re.compile(
    r"(?:mystagingwebsite\.com|\.staging\.|^example\.(?:com|org|net)$|\.invalid$|\.local$|^localhost$)",
    re.I,
)

_NON_PRODUCT_PATH_RE = re.compile(
    r"^/(?:login|signin|giris|uye-girisi|cart|sepet|checkout|search|arama|404|error|captcha)(?:/|$)",
    re.I,
)

_MARKETPLACE_CANONICAL: dict[str, str] = {
    "trendyol": "Trendyol",
    "n11": "n11",
    "hepsiburada": "Hepsiburada",
    "hepsi burada": "Hepsiburada",
    "pazarama": "Pazarama",
    "pttavm": "PttAVM",
    "koctas": "Koçtaş",
    "koçtaş": "Koçtaş",
    "ciceksepeti": "Çiçeksepeti",
    "çiçeksepeti": "Çiçeksepeti",
    "idefix": "idefix",
    "amazon": "Amazon Türkiye",
    "amazon turkiye": "Amazon Türkiye",
    "amazon türkiye": "Amazon Türkiye",
}

RETAILER_DOMAIN_MAP: dict[str, tuple[str, ...]] = {
    "trendyol": ("trendyol.com",),
    "hepsiburada": ("hepsiburada.com",),
    "hepsi burada": ("hepsiburada.com",),
    "n11": ("n11.com",),
    "pazarama": ("pazarama.com",),
    "amazon": ("amazon.com.tr",),
    "amazon turkiye": ("amazon.com.tr",),
    "amazon türkiye": ("amazon.com.tr",),
    "amazon.com.tr": ("amazon.com.tr",),
    "mediamarkt": ("mediamarkt.com.tr",),
    "pttavm": ("pttavm.com",),
    "avansas": ("avansas.com",),
    "teknosa": ("teknosa.com",),
    "vatan": ("vatanbilgisayar.com",),
    "vatan bilgisayar": ("vatanbilgisayar.com",),
    "migros": ("migros.com.tr",),
    "mion": ("migros.com.tr",),
    "sok": ("sokmarket.com.tr", "ceptesok.com"),
    "şok": ("sokmarket.com.tr", "ceptesok.com"),
    "koctas": ("koctas.com.tr",),
    "koçtaş": ("koctas.com.tr",),
    "idefix": ("idefix.com",),
    "dr": ("dr.com.tr",),
    "d&r": ("dr.com.tr",),
    "boyner": ("boyner.com.tr",),
    "gratis": ("gratis.com",),
    "gratis turkiye": ("gratis.com",),
    "gratis türkiye": ("gratis.com",),
    "rossmann": ("rossmann.com.tr",),
    "rossmann turkiye": ("rossmann.com.tr",),
    "rossmann türkiye": ("rossmann.com.tr",),
    "eveshop": ("eveshop.com.tr",),
    "eve shop": ("eveshop.com.tr",),
    "watsons": ("watsons.com.tr",),
    "ciceksepeti": ("ciceksepeti.com",),
    "çiçeksepeti": ("ciceksepeti.com",),
    "a101": ("a101.com.tr",),
    "bim": ("bim.com.tr",),
    "carrefoursa": ("carrefoursa.com",),
    "itopya": ("itopya.com",),
    "incehesap": ("incehesap.com",),
    "sinerji": ("sinerji.gen.tr",),
    "gaming.gen.tr": ("gaming.gen.tr",),
    "happy.com.tr": ("happy.com.tr",),
    "happy center": ("happy.com.tr",),
    "kozvit": ("kozvit.com",),
    "ofisostim.com": ("ofisostim.com",),
    "ofiskirtasiye.com": ("ofiskirtasiye.com",),
    "markalarofisi.com": ("markalarofisi.com",),
    "bebekya.com": ("bebekya.com",),
}

_GENERIC_SELLERS = {"", "source", "retailer", "store", "shop", "unknown", "configured sources", "comparison site"}

_META_REFRESH_RE = re.compile(
    r'<meta[^>]+http-equiv=["\']?refresh["\']?[^>]+content=["\'][^"\']*url\s*=\s*([^"\'\s;>]+)',
    re.I,
)
_JS_REDIRECT_RE = re.compile(
    r'(?:window\.location(?:\.href)?|location\.replace)\s*(?:=|\()\s*["\'](https?://[^"\']+)["\']',
    re.I,
)
_CHALLENGE_HTML_RE = re.compile(
    r"captcha|verify you are (?:a )?human|cf-chl|robot check|access denied|attention required|px-captcha",
    re.I,
)


def _normalize_key(text: str) -> str:
    return (
        text.casefold()
        .replace("ı", "i")
        .replace("İ", "i")
        .replace("ğ", "g")
        .replace("ü", "u")
        .replace("ş", "s")
        .replace("ö", "o")
        .replace("ç", "c")
        .strip()
    )


def canonical_retailer_name(seller: str | None, url: str | None = None) -> str | None:
    """Normalize marketplace sub-merchant suffixes (e.g., Trendyol/Betaplus -> Trendyol) while preserving store names."""
    clean = (seller or "").strip()
    if clean and "/" in clean:
        prefix = clean.split("/", 1)[0].strip()
        pref_low = prefix.casefold()
        pref_norm = _normalize_key(prefix)
        if pref_low in _MARKETPLACE_CANONICAL:
            return _MARKETPLACE_CANONICAL[pref_low]
        if pref_norm in _MARKETPLACE_CANONICAL:
            return _MARKETPLACE_CANONICAL[pref_norm]
    if clean:
        low = clean.casefold()
        norm = _normalize_key(clean)
        if low in _MARKETPLACE_CANONICAL:
            return _MARKETPLACE_CANONICAL[low]
        if norm in _MARKETPLACE_CANONICAL:
            return _MARKETPLACE_CANONICAL[norm]
        return clean
    if url:
        host = (urlparse(url).hostname or "").lower().removeprefix("www.")
        if host and host not in COMPARISON_HOSTS and host not in INTERMEDIATE_REDIRECT_HOSTS and not INVALID_RETAILER_HOST_RE.search(host):
            return host
    return None


def _seller_matches_host(expected_seller: str, host: str) -> bool:
    clean = canonical_retailer_name(expected_seller) or expected_seller.strip()
    norm_s = _normalize_key(clean)
    low_s = clean.casefold()
    if norm_s in _GENERIC_SELLERS or low_s in _GENERIC_SELLERS:
        return True
    allowed = RETAILER_DOMAIN_MAP.get(low_s) or RETAILER_DOMAIN_MAP.get(norm_s)
    if allowed:
        return any(host == dom or host.endswith("." + dom) for dom in allowed)
    # Unknown retailer: require normalized alphanumeric stem (>= 4 chars) to appear in host
    stripped = re.sub(r"\.(?:com\.tr|com|net|org|tr|gen\.tr)$", "", norm_s)
    stem = re.sub(r"[^a-z0-9]", "", stripped)
    if len(stem) >= 4:
        return stem in re.sub(r"[^a-z0-9]", "", host)
    return True


def verify_retailer_product_url(
    url: str | None,
    expected_seller: str | None = None,
    *,
    skip_dns: bool = False,
) -> bool:
    """Return True only when url is a safe public external retailer product/offer page matching expected_seller."""
    if not url or not isinstance(url, str):
        return False
    clean = url.strip()
    try:
        validate_public_url(clean, allowed_hosts=None, skip_dns=skip_dns)
    except NetworkFetchError:
        return False
    parsed = urlparse(clean)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    if host in COMPARISON_HOSTS or host in INTERMEDIATE_REDIRECT_HOSTS:
        return False
    if INVALID_RETAILER_HOST_RE.search(host):
        return False
    path = parsed.path or ""
    if not path.strip("/"):
        return False
    if _NON_PRODUCT_PATH_RE.match(path):
        return False
    if expected_seller and expected_seller.strip():
        return _seller_matches_host(expected_seller, host)
    return True


@dataclass
class RedirectResolution:
    original_url: str
    resolved_url: str | None = None
    verified: bool = False
    redirect_type: str = "unresolved"  # direct | http_301 | http_302 | http_307 | http_308 | html_redirect | restricted | loop | invalid_target | error
    hops: int = 0
    status_codes: list[int] = field(default_factory=list)
    error: str | None = None


def _extract_html_redirect_target(body: str, base_url: str) -> str | None:
    if not body or _CHALLENGE_HTML_RE.search(body[:12_000]):
        return None
    m = _META_REFRESH_RE.search(body[:12_000])
    if m:
        return urljoin(base_url, html_lib.unescape(m.group(1).strip()))
    jm = _JS_REDIRECT_RE.search(body[:12_000])
    if jm:
        return html_lib.unescape(jm.group(1).strip())
    return None


async def resolve_offer_redirect(
    client: ScrapingHttpClient,
    offer_url: str,
    *,
    expected_seller: str | None = None,
    min_interval: float = 0.6,
    budget: RequestBudget | None = None,
    max_hops: int = 5,
) -> RedirectResolution:
    """Safely resolve a comparison-site redirect URL into a verified direct retailer product URL.

    Never fetches the final retailer product page; stops and verifies as soon as the Location/HTML
    target resolves to a legitimate external retailer host.
    """
    skip_dns = getattr(client, "_transport", None) is not None
    clean_orig = (offer_url or "").strip()
    if not clean_orig:
        return RedirectResolution(original_url=offer_url, redirect_type="invalid_target", error="Empty offer URL.")

    cache: dict[tuple[str, str], RedirectResolution] = getattr(client, "_redirect_cache", None)  # type: ignore[assignment]
    if cache is None:
        cache = {}
        try:
            setattr(client, "_redirect_cache", cache)
        except Exception:  # noqa: BLE001
            pass
    cache_key = (clean_orig, (expected_seller or "").casefold())
    if cache_key in cache:
        return cache[cache_key]

    # Direct retailer URL already present — validate without any HTTP request
    if verify_retailer_product_url(clean_orig, expected_seller=expected_seller, skip_dns=skip_dns):
        res = RedirectResolution(original_url=clean_orig, resolved_url=clean_orig, verified=True, redirect_type="direct", hops=0)
        cache[cache_key] = res
        return res

    # Validate starting URL safety before issuing any network call
    try:
        validate_public_url(clean_orig, allowed_hosts=None, skip_dns=skip_dns)
    except NetworkFetchError as exc:
        res = RedirectResolution(original_url=clean_orig, redirect_type="invalid_target", error=exc.message)
        cache[cache_key] = res
        return res

    start_host = (urlparse(clean_orig).hostname or "").lower()
    if start_host not in COMPARISON_HOSTS and start_host not in INTERMEDIATE_REDIRECT_HOSTS:
        res = RedirectResolution(
            original_url=clean_orig,
            redirect_type="invalid_target",
            error="Offer URL failed retailer domain or product-path verification.",
        )
        cache[cache_key] = res
        return res

    if budget is not None:
        try:
            budget.take()
        except Exception as exc:  # noqa: BLE001
            return RedirectResolution(original_url=clean_orig, redirect_type="error", error=str(exc))

    http_client = client._get_client({})
    current = clean_orig
    visited: set[str] = set()
    status_codes: list[int] = []
    hops = 0
    last_redir_type = "unresolved"

    for _ in range(max_hops):
        if current in visited:
            res = RedirectResolution(
                original_url=clean_orig, redirect_type="loop", hops=hops,
                status_codes=status_codes, error="Redirect loop detected.",
            )
            cache[cache_key] = res
            return res
        visited.add(current)
        cur_host = (urlparse(current).hostname or "").lower()
        await client._wait(cur_host, min_interval)
        try:
            resp = await http_client.get(current, follow_redirects=False)
        except httpx.HTTPError as exc:
            res = RedirectResolution(
                original_url=clean_orig, redirect_type="error", hops=hops,
                status_codes=status_codes, error=f"{type(exc).__name__}: {exc}",
            )
            cache[cache_key] = res
            return res
        client.requests_made += 1
        status_codes.append(resp.status_code)

        if resp.status_code in (401, 403, 429, 503):
            res = RedirectResolution(
                original_url=clean_orig, redirect_type="restricted", hops=hops,
                status_codes=status_codes, error=f"HTTP {resp.status_code} when resolving offer redirect.",
            )
            cache[cache_key] = res
            return res

        if resp.is_redirect and resp.headers.get("location"):
            hops += 1
            last_redir_type = f"http_{resp.status_code}"
            nxt = urljoin(current, resp.headers["location"].strip())
            try:
                validate_public_url(nxt, allowed_hosts=None, skip_dns=skip_dns)
            except NetworkFetchError as exc:
                res = RedirectResolution(
                    original_url=clean_orig, redirect_type="invalid_target", hops=hops,
                    status_codes=status_codes, error=f"Blocked unsafe redirect target: {exc.message}",
                )
                cache[cache_key] = res
                return res
            nxt_host = (urlparse(nxt).hostname or "").lower()
            if nxt_host in COMPARISON_HOSTS or nxt_host in INTERMEDIATE_REDIRECT_HOSTS:
                current = nxt
                continue
            ok = verify_retailer_product_url(nxt, expected_seller=expected_seller, skip_dns=skip_dns)
            res = RedirectResolution(
                original_url=clean_orig,
                resolved_url=nxt if ok else None,
                verified=ok,
                redirect_type=last_redir_type if ok else "invalid_target",
                hops=hops,
                status_codes=status_codes,
                error=None if ok else f"Final destination '{nxt_host}' did not match expected retailer '{expected_seller}' or product path.",
            )
            cache[cache_key] = res
            return res

        ctype = (resp.headers.get("content-type") or "").lower()
        if resp.status_code == 200 and "html" in ctype:
            html_target = _extract_html_redirect_target(resp.text, current)
            if html_target:
                hops += 1
                last_redir_type = "html_redirect"
                try:
                    validate_public_url(html_target, allowed_hosts=None, skip_dns=skip_dns)
                except NetworkFetchError as exc:
                    res = RedirectResolution(
                        original_url=clean_orig, redirect_type="invalid_target", hops=hops,
                        status_codes=status_codes, error=f"Blocked unsafe HTML redirect: {exc.message}",
                    )
                    cache[cache_key] = res
                    return res
                t_host = (urlparse(html_target).hostname or "").lower()
                if t_host in COMPARISON_HOSTS or t_host in INTERMEDIATE_REDIRECT_HOSTS:
                    current = html_target
                    continue
                ok = verify_retailer_product_url(html_target, expected_seller=expected_seller, skip_dns=skip_dns)
                res = RedirectResolution(
                    original_url=clean_orig,
                    resolved_url=html_target if ok else None,
                    verified=ok,
                    redirect_type="html_redirect" if ok else "invalid_target",
                    hops=hops,
                    status_codes=status_codes,
                    error=None if ok else f"HTML redirect target '{t_host}' failed verification.",
                )
                cache[cache_key] = res
                return res

        res = RedirectResolution(
            original_url=clean_orig, redirect_type="unresolved", hops=hops,
            status_codes=status_codes, error=f"HTTP {resp.status_code} did not redirect to a retailer product URL.",
        )
        cache[cache_key] = res
        return res

    res = RedirectResolution(
        original_url=clean_orig, redirect_type="loop", hops=hops,
        status_codes=status_codes, error="Exceeded maximum redirect hops.",
    )
    cache[cache_key] = res
    return res
