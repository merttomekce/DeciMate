"""Shared, polite page access used by every source adapter.

Guarantees, regardless of the adapter:

* robots.txt is fetched, cached and enforced (wildcard aware) before every request;
* requests are spaced per host (``min_interval``) and capped per run (``budget``);
* the bot identifies itself honestly (no browser impersonation);
* a CAPTCHA / security challenge / 403 / 429 is *reported*, never worked around;
* only hosts registered for the source can be requested (no open fetcher);
* responses are size-limited and timeouts are enforced.
"""

from __future__ import annotations

import asyncio
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import urljoin, urlparse

import httpx

from ..config import Settings
from ..db.models import utcnow
from ..llm.netguard import check_url
from ..services.errors import DomainError
from .robots import RobotsPolicy


class FetchProblem(Exception):
    """Base class for access problems that must be surfaced to source health."""

    kind = "error"

    def __init__(self, message: str, url: str | None = None, status: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.url = url
        self.status = status


class RobotsBlocked(FetchProblem):
    kind = "robots_blocked"


class AccessBlocked(FetchProblem):
    """The site answered with a challenge / forbidden / rate-limit response. Not retried."""

    kind = "blocked"


class BudgetExhausted(FetchProblem):
    kind = "budget"


class FetchFailed(FetchProblem):
    kind = "error"


_CHALLENGE = re.compile(
    r"captcha|g[üu]venlik do[ğg]rulamas|robot check|verify you are (?:a )?human|cf-chl|are you a robot|enter the characters you see|"
    r"unusual traffic|access denied|attention required|px-captcha|datadome",
    re.I,
)


@dataclass
class FetchResult:
    url: str
    final_url: str
    status: int
    text: str
    content_type: str
    retrieved_at: datetime
    elapsed_ms: int


@dataclass
class RequestBudget:
    """Maximum requests one source may make in one run."""

    limit: int
    used: int = 0

    def take(self) -> None:
        if self.used >= self.limit:
            raise BudgetExhausted(f"Request budget of {self.limit} reached for this run.")
        self.used += 1


class HostLimiter:
    """Cross-session spacing between requests to the same host (thread safe, loop agnostic)."""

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
class _RobotsEntry:
    policy: RobotsPolicy
    fetched_at: float


class PoliteHttpClient:
    def __init__(
        self,
        settings: Settings,
        *,
        limiter: HostLimiter | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], object] = asyncio.sleep,
        clock: Callable[[], datetime] = utcnow,
        mono: Callable[[], float] = time.monotonic,
    ) -> None:
        self.settings = settings
        self.limiter = limiter or HostLimiter()
        self._transport = transport
        self._sleep = sleep
        self._clock = clock
        self._mono = mono
        self._robots: dict[str, _RobotsEntry] = {}
        self._cache: dict[str, FetchResult] = {}
        self.requests_made = 0

    # ------------------------------------------------------------------ robots
    async def _robots_for(self, client: httpx.AsyncClient, url: str) -> RobotsPolicy:
        p = urlparse(url)
        origin = f"{p.scheme}://{p.netloc}"
        entry = self._robots.get(origin)
        ttl = self.settings.robots_cache_minutes * 60
        if entry and self._mono() - entry.fetched_at < ttl:
            return entry.policy
        text: str | None = None
        try:
            await self._wait(p.netloc, 1.0)
            r = await client.get(f"{origin}/robots.txt")
            if r.status_code == 200:
                text = r.text
            elif r.status_code in (401, 403):
                # Access denied to robots.txt itself: be conservative and treat the site as disallowed.
                policy = RobotsPolicy("User-agent: *\nDisallow: /", self.settings.bot_robots_token)
                self._robots[origin] = _RobotsEntry(policy, self._mono())
                return policy
            # 404 and other 4xx = no robots file = everything allowed (RFC 9309)
        except httpx.HTTPError:
            pass
        policy = RobotsPolicy(text, self.settings.bot_robots_token)
        self._robots[origin] = _RobotsEntry(policy, self._mono())
        return policy

    async def _wait(self, host: str, interval: float) -> None:
        delay = self.limiter.reserve(host, interval)
        if delay > 0:
            res = self._sleep(delay)
            if asyncio.iscoroutine(res):
                await res

    # ------------------------------------------------------------------ requests
    async def get(
        self,
        url: str,
        *,
        allowed_hosts: set[str],
        min_interval: float = 2.5,
        budget: RequestBudget | None = None,
        accept: str = "text/html,application/xhtml+xml,application/json;q=0.9",
        use_cache: bool = True,
    ) -> FetchResult:
        if use_cache and url in self._cache:
            return self._cache[url]
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        if parsed.scheme not in ("http", "https") or host not in {h.lower() for h in allowed_hosts}:
            raise FetchFailed(f"Host '{host}' is not registered for this source.", url)
        try:
            check_url(url, self.settings.allow_private_fetch_urls)
        except DomainError as exc:
            raise FetchFailed(exc.message, url) from None

        headers = {"User-Agent": self.settings.bot_user_agent, "Accept": accept, "Accept-Language": "tr,en;q=0.7"}
        timeout = httpx.Timeout(self.settings.discovery_http_timeout_seconds)
        async with httpx.AsyncClient(headers=headers, timeout=timeout, follow_redirects=False, transport=self._transport) as client:
            policy = await self._robots_for(client, url)
            decision = policy.check(url)
            if not decision.allowed:
                raise RobotsBlocked(f"robots.txt disallows {parsed.path} (rule: {decision.matched_rule}).", url)
            interval = max(min_interval, decision.crawl_delay or 0.0)
            if budget is not None:
                budget.take()
            await self._wait(host, interval)
            t0 = self._mono()
            current = url
            resp: httpx.Response | None = None
            for _ in range(4):  # manual redirects: every hop is re-validated
                try:
                    resp = await client.get(current)
                except httpx.HTTPError as exc:
                    raise FetchFailed(f"{type(exc).__name__}: {exc}", current) from None
                self.requests_made += 1
                if resp.is_redirect and resp.headers.get("location"):
                    nxt = urljoin(current, resp.headers["location"])
                    nh = (urlparse(nxt).hostname or "").lower()
                    if nh not in {h.lower() for h in allowed_hosts}:
                        raise FetchFailed(f"Redirect to unregistered host '{nh}' refused.", nxt)
                    if not policy.check(nxt).allowed and nh == host:
                        raise RobotsBlocked(f"robots.txt disallows redirect target {nxt}.", nxt)
                    current = nxt
                    await self._wait(nh, interval)
                    continue
                break
            else:
                raise FetchFailed("Too many redirects.", url)
            assert resp is not None

        body = resp.text[: self.settings.discovery_max_response_bytes]
        ctype = resp.headers.get("content-type", "")
        if resp.status_code in (401, 403, 429, 503) or (resp.status_code == 200 and _CHALLENGE.search(body[:20000]) and "ld+json" not in body[:200000]):
            kind = "rate limit" if resp.status_code == 429 else "challenge / access restriction"
            raise AccessBlocked(
                f"The site returned HTTP {resp.status_code} ({kind}). Automated access is not attempted further; no bypass is tried.",
                current,
                resp.status_code,
            )
        if resp.status_code >= 400:
            raise FetchFailed(f"HTTP {resp.status_code}", current, resp.status_code)
        result = FetchResult(url, current, resp.status_code, body, ctype, self._clock(), int((self._mono() - t0) * 1000))
        self._cache[url] = result
        return result

    async def post_json(self, url: str, payload: dict, headers: dict[str, str], *, allowed_hosts: set[str]) -> dict:
        """Used by official-API adapters. robots.txt does not apply to documented APIs."""
        host = (urlparse(url).hostname or "").lower()
        if host not in {h.lower() for h in allowed_hosts}:
            raise FetchFailed(f"Host '{host}' is not registered for this source.", url)
        timeout = httpx.Timeout(self.settings.discovery_http_timeout_seconds)
        async with httpx.AsyncClient(timeout=timeout, transport=self._transport) as client:
            try:
                r = await client.post(url, json=payload, headers={"User-Agent": self.settings.bot_user_agent, **headers})
            except httpx.HTTPError as exc:
                raise FetchFailed(f"{type(exc).__name__}: {exc}", url) from None
        self.requests_made += 1
        if r.status_code in (401, 403, 429):
            raise AccessBlocked(f"API answered HTTP {r.status_code}: {r.text[:200]}", url, r.status_code)
        if r.status_code >= 400:
            raise FetchFailed(f"API answered HTTP {r.status_code}: {r.text[:200]}", url, r.status_code)
        try:
            return r.json()
        except ValueError:
            raise FetchFailed("API returned non-JSON content.", url) from None

    async def post_form(self, url: str, data: dict[str, str], *, allowed_hosts: set[str]) -> dict:
        host = (urlparse(url).hostname or "").lower()
        if host not in {h.lower() for h in allowed_hosts}:
            raise FetchFailed(f"Host '{host}' is not registered for this source.", url)
        timeout = httpx.Timeout(self.settings.discovery_http_timeout_seconds)
        async with httpx.AsyncClient(timeout=timeout, transport=self._transport) as client:
            try:
                r = await client.post(url, data=data, headers={"User-Agent": self.settings.bot_user_agent})
            except httpx.HTTPError as exc:
                raise FetchFailed(f"{type(exc).__name__}: {exc}", url) from None
        self.requests_made += 1
        if r.status_code >= 400:
            raise AccessBlocked(f"Token endpoint answered HTTP {r.status_code}.", url, r.status_code)
        try:
            return r.json()
        except ValueError:
            raise FetchFailed("Token endpoint returned non-JSON content.", url) from None
