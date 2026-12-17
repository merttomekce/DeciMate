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

    def __init__(self, message: str, url: str | None = None, status: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.url = url
        self.status = status


class RobotsDisallowedError(ScrapingError):
    kind = "robots_blocked"


class AccessRestrictedError(ScrapingError):
    """Returned when the target site presents HTTP 401/403/429 or a CAPTCHA/challenge. Never bypassed."""

    kind = "blocked"


class CredentialsMissingError(ScrapingError):
    kind = "credentials_missing"


class BudgetExceededError(ScrapingError):
    kind = "budget"


class NetworkFetchError(ScrapingError):
    kind = "error"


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
        max_response_bytes: int = 1_500_000,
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
        self.requests_made = 0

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
            return entry.policy
        text: str | None = None
        try:
            await self._wait(parsed.netloc, 1.0)
            r = await client.get(f"{origin}/robots.txt")
            if r.status_code == 200:
                text = r.text
            elif r.status_code in (401, 403):
                policy = RobotsPolicy("User-agent: *\nDisallow: /", BOT_ROBOTS_TOKEN)
                self._robots[origin] = _RobotsCacheEntry(policy, self._mono())
                return policy
        except httpx.HTTPError:
            pass
        policy = RobotsPolicy(text, BOT_ROBOTS_TOKEN)
        self._robots[origin] = _RobotsCacheEntry(policy, self._mono())
        return policy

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
            return self._cache[url]
        validate_public_url(url, allowed_hosts, skip_dns=self._transport is not None)
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        headers = {
            "User-Agent": BOT_USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/json;q=0.9",
            "Accept-Language": "tr,en;q=0.8",
        }
        async with httpx.AsyncClient(
            headers=headers,
            timeout=httpx.Timeout(self._timeout),
            follow_redirects=False,
            transport=self._transport,
        ) as client:
            policy = await self._robots_policy(client, url)
            decision = policy.check(url)
            if not decision.allowed:
                raise RobotsDisallowedError(
                    f"robots.txt disallows '{parsed.path}' (matched '{decision.matched_rule}').",
                    url,
                )
            interval = max(min_interval, decision.crawl_delay or 0.0)
            if budget is not None:
                budget.take()
            await self._wait(host, interval)
            t0 = self._mono()
            current = url
            resp: httpx.Response | None = None
            for _ in range(4):
                try:
                    resp = await client.get(current)
                except httpx.HTTPError as exc:
                    raise NetworkFetchError(f"{type(exc).__name__}: {exc}", current) from None
                self.requests_made += 1
                if resp.is_redirect and resp.headers.get("location"):
                    nxt = urljoin(current, resp.headers["location"])
                    validate_public_url(nxt, allowed_hosts, skip_dns=self._transport is not None)
                    nxt_host = (urlparse(nxt).hostname or "").lower()
                    if nxt_host == host and not policy.check(nxt).allowed:
                        raise RobotsDisallowedError(f"robots.txt disallows redirect target {nxt}.", nxt)
                    current = nxt
                    await self._wait(nxt_host, interval)
                    continue
                break
            else:
                raise NetworkFetchError("Exceeded maximum redirects.", url)
            assert resp is not None

        body = resp.text[: self._max_bytes]
        ctype = resp.headers.get("content-type", "")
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
