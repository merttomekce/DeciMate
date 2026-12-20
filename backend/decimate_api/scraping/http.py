"""Generic Scraping Engine HTTP client: polite access, robots.txt, rate limits, SSRF protection,
redirect validation, and honest reporting of CAPTCHA/anti-bot restrictions without bypass.
"""

from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urljoin, urlparse

import httpx

from .robots import RobotsPolicy

BOT_USER_AGENT = "DeciMateBot/1.0 (+https://decimate.local/bot; polite product research)"
BOT_ROBOTS_TOKEN = "DeciMateBot"


class ScrapingError(Exception):
    kind = "error"

    def __init__(
        self,
        message: str,
        url: str | None = None,
        status: int | None = None,
        *,
        stage: str = "http_request",
        kind: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.url = url
        self.status = status
        self.stage = stage
        if kind is not None:
            self.kind = kind


class RobotsDisallowedError(ScrapingError):
    kind = "robots_blocked"


class AccessRestrictedError(ScrapingError):
    """Returned when the target site presents HTTP 401/403/429 or a CAPTCHA/challenge. Never bypassed."""

    kind = "access_restricted"


class CredentialsMissingError(ScrapingError):
    kind = "credentials_missing"


class BudgetExceededError(ScrapingError):
    kind = "budget_exceeded"


class NetworkFetchError(ScrapingError):
    kind = "connection_error"


_CHALLENGE_RE = re.compile(
    r"captcha|g[üu]venlik do[ğg]rulamas|robot check|verify you are (?:a )?human|cf-chl|"
    r"are you a robot|enter the characters you see|unusual traffic|access denied|"
    r"attention required|px-captcha|datadome|api-services-support@amazon|"
    r"automated access to amazon data|validatecaptcha",
    re.I,
)


def validate_public_url(url: str, allowed_hosts: set[str] | None = None, *, skip_dns: bool = False) -> str:
    """Validate scheme, host allowlist, embedded credentials, and non-private DNS IPs."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https") or not host:
        raise NetworkFetchError("URL must use http or https with a valid hostname.", url)
    if parsed.username is not None or parsed.password is not None:
        raise NetworkFetchError("URLs must not contain embedded credentials.", url)
    if allowed_hosts is not None and host not in {h.lower() for h in allowed_hosts}:
        raise NetworkFetchError(f"Host '{host}' is not registered in approved source hosts.", url)
    if host in ("localhost", "127.0.0.1", "::1"):
        raise NetworkFetchError("Loopback addresses are not permitted.", url)
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            raise NetworkFetchError("Private or reserved IP addresses are not permitted.", url)
        return url
    except ValueError:
        pass
    if skip_dns:
        return url
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        raise NetworkFetchError(f"Could not resolve hostname '{host}'.", url) from None
    for info in infos:
        addr = ipaddress.ip_address(info[4][0])
        if addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_reserved or addr.is_multicast or addr.is_unspecified:
            raise NetworkFetchError("Resolved address points to a private or restricted network.", url)
    return url


@dataclass
class HttpFetchResult:
    url: str
    final_url: str
    status: int
    text: str
    content_type: str
    retrieved_at: datetime
    elapsed_ms: int


@dataclass
class RequestBudget:
    limit: int
    used: int = 0

    def take(self) -> None:
        if self.used >= self.limit:
            raise BudgetExceededError(f"Request budget ({self.limit}) exhausted for this source run.")
        self.used += 1


class HostRateLimiter:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._next: dict[str, float] = {}
        self._lock = threading.Lock()
        self._clock = clock

    def reserve(self, host: str, interval: float) -> float:
        with self._lock:
            now = self._clock()
            start = max(now, self._next.get(host, 0.0))
            self._next[host] = start + interval
            return max(0.0, start - now)


@dataclass
class _RobotsCacheEntry:
    policy: RobotsPolicy
    fetched_at: float
    restricted_status: int | None = None


class ScrapingHttpClient:
    def __init__(
        self,
        *,
        limiter: HostRateLimiter | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], object] = asyncio.sleep,
        clock: Callable[[], datetime] | None = None,
        mono: Callable[[], float] = time.monotonic,
        timeout_seconds: float = 15.0,
        max_response_bytes: int = 2_500_000,
        robots_ttl_seconds: float = 3600.0,
    ) -> None:
        self.limiter = limiter or HostRateLimiter()
        self._transport = transport
        self._sleep = sleep
        self._clock = clock or (lambda: datetime.now(UTC))
        self._mono = mono
        self._timeout = timeout_seconds
        self._max_bytes = max_response_bytes
        self._robots_ttl = robots_ttl_seconds
        self._robots: dict[str, _RobotsCacheEntry] = {}
        self._cache: dict[str, HttpFetchResult] = {}
        self._client: httpx.AsyncClient | None = None
        self.last_fetch_meta: dict[str, object] = {}
        self.requests_made = 0

    def _get_client(self, headers: dict[str, str]) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                headers={
                    "User-Agent": BOT_USER_AGENT,
                    "Accept": "text/html,application/xhtml+xml,application/json;q=0.9",
                    "Accept-Language": "tr,en;q=0.8",
                },
                timeout=httpx.Timeout(self._timeout),
                follow_redirects=False,
                transport=self._transport,
            )
        return self._client

    async def aclose(self) -> None:
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
        self._client = None

    def now(self) -> datetime:
        return self._clock()

    async def _wait(self, host: str, interval: float) -> None:
        delay = self.limiter.reserve(host, interval)
        if delay > 0:
            res = self._sleep(delay)
            if asyncio.iscoroutine(res):
                await res

    async def _robots_policy(self, client: httpx.AsyncClient, url: str) -> RobotsPolicy:
        parsed = urlparse(url)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        entry = self._robots.get(origin)
        if entry and (self._mono() - entry.fetched_at) < self._robots_ttl:
            if entry.restricted_status is not None:
                raise AccessRestrictedError(
                    f"HTTP {entry.restricted_status} access restriction when requesting robots.txt (WAF/CDN blocked automated client without bypass).",
                    f"{origin}/robots.txt",
                    entry.restricted_status,
                    stage="robots_check",
                )
            return entry.policy
        text: str | None = None
        for attempt in range(3):
            try:
                await self._wait(parsed.netloc, 1.0)
                r = await client.get(f"{origin}/robots.txt", headers={"Accept": "text/plain,*/*;q=0.8"})
                self.last_fetch_meta = {
                    "url": f"{origin}/robots.txt",
                    "final_url": str(r.url),
                    "status": r.status_code,
                    "content_type": r.headers.get("content-type", ""),
                }
                if r.status_code == 200:
                    text = r.text
                elif r.status_code in (401, 403):
                    policy = RobotsPolicy("User-agent: *\nDisallow: /", BOT_ROBOTS_TOKEN)
                    self._robots[origin] = _RobotsCacheEntry(policy, self._mono(), restricted_status=r.status_code)
                    raise AccessRestrictedError(
                        f"HTTP {r.status_code} access restriction when requesting robots.txt (WAF/CDN blocked automated client without bypass).",
                        f"{origin}/robots.txt",
                        r.status_code,
                        stage="robots_check",
                    )
                break
            except (httpx.ConnectError, httpx.RemoteProtocolError):
                if attempt < 2:
                    res = self._sleep(0.5 * (attempt + 1))
                    if asyncio.iscoroutine(res):
                        await res
                    continue
                break
            except httpx.HTTPError:
                break
        policy = RobotsPolicy(text, BOT_ROBOTS_TOKEN)
        self._robots[origin] = _RobotsCacheEntry(policy, self._mono())
        return policy

    async def can_fetch(self, url: str, *, allowed_hosts: set[str]) -> bool:
        """Check whether robots.txt allows fetching a URL without consuming request budget."""
        try:
            validate_public_url(url, allowed_hosts, skip_dns=self._transport is not None)
        except NetworkFetchError:
            return False
        parsed = urlparse(url)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        entry = self._robots.get(origin)
        if entry and (self._mono() - entry.fetched_at) < self._robots_ttl:
            if entry.restricted_status is not None:
                return False
            return entry.policy.check(url).allowed
        client = self._get_client({"Accept": "text/plain,*/*;q=0.8"})
        try:
            policy = await self._robots_policy(client, url)
            return policy.check(url).allowed
        except AccessRestrictedError:
            return False

    async def get(
        self,
        url: str,
        *,
        allowed_hosts: set[str],
        min_interval: float = 2.5,
        budget: RequestBudget | None = None,
        use_cache: bool = True,
    ) -> HttpFetchResult:
        if use_cache and url in self._cache:
            cached = self._cache[url]
            self.last_fetch_meta = {
                "url": cached.url,
                "final_url": cached.final_url,
                "status": cached.status,
                "content_type": cached.content_type,
                "elapsed_ms": cached.elapsed_ms,
                "cached": True,
            }
            return cached
        validate_public_url(url, allowed_hosts, skip_dns=self._transport is not None)
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        client = self._get_client({})
        policy = await self._robots_policy(client, url)
        decision = policy.check(url)
        if not decision.allowed:
            raise RobotsDisallowedError(
                f"robots.txt disallows '{parsed.path}' (matched '{decision.matched_rule}').",
                url,
                stage="robots_check",
            )
        interval = max(min_interval, decision.crawl_delay or 0.0)
        if budget is not None:
            budget.take()
        await self._wait(host, interval)
        t0 = self._mono()
        current = url
        resp: httpx.Response | None = None
        for _ in range(4):
            resp = None
            for attempt in range(3):
                try:
                    resp = await client.get(current)
                    break
                except (httpx.ConnectError, httpx.RemoteProtocolError) as exc:
                    if attempt < 2:
                        res = self._sleep(0.5 * (attempt + 1))
                        if asyncio.iscoroutine(res):
                            await res
                        continue
                    self.last_fetch_meta = {"url": url, "final_url": current, "status": None, "content_type": ""}
                    raise NetworkFetchError(
                        f"{type(exc).__name__}: {exc}", current, stage="http_request", kind="connection_error",
                    ) from None
                except httpx.TimeoutException as exc:
                    self.last_fetch_meta = {"url": url, "final_url": current, "status": None, "content_type": ""}
                    raise NetworkFetchError(
                        f"{type(exc).__name__}: {exc}", current, stage="http_request", kind="timeout",
                    ) from None
                except httpx.HTTPError as exc:
                    self.last_fetch_meta = {"url": url, "final_url": current, "status": None, "content_type": ""}
                    raise NetworkFetchError(
                        f"{type(exc).__name__}: {exc}", current, stage="http_request", kind="connection_error",
                    ) from None
            assert resp is not None
            self.requests_made += 1
            if resp.is_redirect and resp.headers.get("location"):
                nxt = urljoin(current, resp.headers["location"])
                validate_public_url(nxt, allowed_hosts, skip_dns=self._transport is not None)
                nxt_host = (urlparse(nxt).hostname or "").lower()
                if nxt_host == host and not policy.check(nxt).allowed:
                    raise RobotsDisallowedError(f"robots.txt disallows redirect target {nxt}.", nxt, stage="robots_check")
                current = nxt
                await self._wait(nxt_host, interval)
                continue
            break
        else:
            raise NetworkFetchError("Exceeded maximum redirects.", url, stage="http_request", kind="connection_error")
        assert resp is not None

        body = resp.text[: self._max_bytes]
        ctype = resp.headers.get("content-type", "")
        elapsed_ms = int((self._mono() - t0) * 1000)
        self.last_fetch_meta = {
            "url": url,
            "final_url": current,
            "status": resp.status_code,
            "content_type": ctype,
            "elapsed_ms": elapsed_ms,
        }
        if resp.status_code == 410:
            raise AccessRestrictedError("HTTP 410 (source page unavailable).", current, 410)
        if resp.status_code in (401, 403, 429, 503) or (
            resp.status_code == 200 and _CHALLENGE_RE.search(body[:20_000]) and "ld+json" not in body[:200_000]
        ):
            reason = "rate limit" if resp.status_code == 429 else "access restriction / verification challenge"
            raise AccessRestrictedError(
                f"HTTP {resp.status_code} ({reason}). Automated access stopped without bypass.",
                current,
                resp.status_code,
            )
        if resp.status_code >= 400:
            raise NetworkFetchError(f"HTTP {resp.status_code}", current, resp.status_code)
        res = HttpFetchResult(url, current, resp.status_code, body, ctype, self._clock(), int((self._mono() - t0) * 1000))
        self._cache[url] = res
        return res

    async def post_json(self, url: str, payload: dict, headers: dict[str, str], *, allowed_hosts: set[str]) -> dict:
        validate_public_url(url, allowed_hosts, skip_dns=self._transport is not None)
        async with httpx.AsyncClient(timeout=httpx.Timeout(self._timeout), transport=self._transport) as client:
            try:
                r = await client.post(url, json=payload, headers={"User-Agent": BOT_USER_AGENT, **headers})
            except httpx.HTTPError as exc:
                raise NetworkFetchError(f"{type(exc).__name__}: {exc}", url) from None
        self.requests_made += 1
        if r.status_code in (401, 403, 429):
            raise AccessRestrictedError(f"API returned HTTP {r.status_code}.", url, r.status_code)
        if r.status_code >= 400:
            raise NetworkFetchError(f"API returned HTTP {r.status_code}.", url, r.status_code)
        try:
            return r.json()
        except ValueError:
            raise NetworkFetchError("API returned invalid JSON.", url) from None

    async def post_form(self, url: str, data: dict[str, str], *, allowed_hosts: set[str]) -> dict:
        validate_public_url(url, allowed_hosts, skip_dns=self._transport is not None)
        async with httpx.AsyncClient(timeout=httpx.Timeout(self._timeout), transport=self._transport) as client:
            try:
                r = await client.post(url, data=data, headers={"User-Agent": BOT_USER_AGENT})
            except httpx.HTTPError as exc:
                raise NetworkFetchError(f"{type(exc).__name__}: {exc}", url) from None
        self.requests_made += 1
        if r.status_code >= 400:
            raise AccessRestrictedError(f"Auth endpoint returned HTTP {r.status_code}.", url, r.status_code)
        try:
            return r.json()
        except ValueError:
            raise NetworkFetchError("Auth endpoint returned invalid JSON.", url) from None
