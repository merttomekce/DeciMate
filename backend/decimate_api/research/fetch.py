"""Page retrieval. Crawl4AI is the primary fetcher; a plain HTTP fetcher is the fallback when
the browser is not installed. Any site may refuse or fail: that is reported, never hidden."""

from __future__ import annotations

import logging
import re
from datetime import datetime
from html.parser import HTMLParser
from typing import Callable, Protocol
from urllib.parse import urljoin

import httpx

from ..config import Settings
from ..db.models import utcnow
from ..llm.netguard import check_url
from ..services.errors import DomainError
from .types import FetchedPage

log = logging.getLogger(__name__)
UA = "Mozilla/5.0 (compatible; DeciMateResearchBot/0.2; +https://example.invalid/decimate)"


class PageFetcher(Protocol):
    name: str

    async def fetch(self, url: str) -> FetchedPage: ...

    async def close(self) -> None: ...


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.title = ""
        self._skip = 0
        self._in_title = False

    def handle_starttag(self, tag, attrs):  # noqa: ANN001
        if tag in ("script", "style", "noscript", "svg"):
            self._skip += 1
        if tag == "title":
            self._in_title = True
        if tag in ("tr", "p", "br", "li", "div", "h1", "h2", "h3", "table"):
            self.parts.append("\n")
        if tag in ("td", "th"):
            self.parts.append(" | ")

    def handle_endtag(self, tag):  # noqa: ANN001
        if tag in ("script", "style", "noscript", "svg") and self._skip:
            self._skip -= 1
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):  # noqa: ANN001
        if self._in_title:
            self.title += data
        elif not self._skip and data.strip():
            self.parts.append(data.strip() + " ")


def html_to_text(html: str) -> tuple[str, str]:
    p = _TextExtractor()
    try:
        p.feed(html)
    except Exception:  # noqa: BLE001
        pass
    text = re.sub(r"[ \t]+", " ", "".join(p.parts))
    text = re.sub(r"\n\s*\n+", "\n", text)
    return p.title.strip(), text.strip()


class HttpFetcher:
    name = "http"

    def __init__(self, settings: Settings, clock: Callable[[], datetime] = utcnow) -> None:
        self._s, self._clock = settings, clock

    async def fetch(self, url: str) -> FetchedPage:
        now = self._clock()
        try:
            current = check_url(url, self._s.allow_private_fetch_urls)
            async with httpx.AsyncClient(timeout=self._s.fetch_timeout_seconds, follow_redirects=False, headers={"User-Agent": UA, "Accept-Language": "tr,en;q=0.8"}) as c:
                for _ in range(5):  # manual redirects so every hop is checked
                    r = await c.get(current)
                    if r.is_redirect and r.headers.get("location"):
                        current = check_url(urljoin(current, r.headers["location"]), self._s.allow_private_fetch_urls)
                        continue
                    break
                else:
                    return FetchedPage(url, current, False, now, error="Too many redirects", fetcher=self.name)
        except DomainError as exc:
            return FetchedPage(url, url, False, now, error=exc.message, fetcher=self.name)
        except httpx.HTTPError as exc:
            return FetchedPage(url, url, False, now, error=f"{type(exc).__name__}: {exc}", fetcher=self.name)
        if r.status_code >= 400:
            return FetchedPage(url, current, False, now, status_code=r.status_code, error=f"HTTP {r.status_code}", fetcher=self.name)
        title, text = html_to_text(r.text)
        return FetchedPage(url, current, True, now, title=title, text=text, html=r.text, status_code=r.status_code, fetcher=self.name)

    async def close(self) -> None:
        return None


class Crawl4AIFetcher:
    name = "crawl4ai"

    def __init__(self, settings: Settings, clock: Callable[[], datetime] = utcnow) -> None:
        self._s, self._clock = settings, clock
        self._crawler = None

    async def _ensure(self):  # noqa: ANN202
        if self._crawler is None:
            from crawl4ai import AsyncWebCrawler, BrowserConfig

            self._crawler = AsyncWebCrawler(config=BrowserConfig(headless=True, verbose=False))
            await self._crawler.start()
        return self._crawler

    async def fetch(self, url: str) -> FetchedPage:
        now = self._clock()
        try:
            check_url(url, self._s.allow_private_fetch_urls)
        except DomainError as exc:
            return FetchedPage(url, url, False, now, error=exc.message, fetcher=self.name)
        from crawl4ai import CacheMode, CrawlerRunConfig

        crawler = await self._ensure()
        res = await crawler.arun(url=url, config=CrawlerRunConfig(cache_mode=CacheMode.BYPASS, page_timeout=self._s.fetch_timeout_seconds * 1000))
        if not res.success:
            return FetchedPage(url, url, False, now, status_code=getattr(res, "status_code", None), error=str(res.error_message or "crawl failed")[:300], fetcher=self.name)
        md = res.markdown
        text = getattr(md, "raw_markdown", None) or str(md or "")
        title = (res.metadata or {}).get("title", "") if isinstance(res.metadata, dict) else ""
        return FetchedPage(url, getattr(res, "redirected_url", None) or url, True, now, title=title, text=text, html=res.html or "", status_code=getattr(res, "status_code", None), fetcher=self.name)

    async def close(self) -> None:
        if self._crawler is not None:
            await self._crawler.close()
            self._crawler = None


class FallbackFetcher:
    """Crawl4AI first; if the browser cannot start (not installed / not set up), use HTTP."""

    name = "crawl4ai+http"

    def __init__(self, settings: Settings, clock: Callable[[], datetime] = utcnow) -> None:
        self._primary: Crawl4AIFetcher | None = Crawl4AIFetcher(settings, clock)
        self._fallback = HttpFetcher(settings, clock)
        self.warnings: list[str] = []

    async def fetch(self, url: str) -> FetchedPage:
        if self._primary is not None:
            try:
                page = await self._primary.fetch(url)
                if page.ok or page.error and "not allowed" in page.error.lower():
                    return page
                retry = await self._fallback.fetch(url)  # browser failed for this URL: try plain HTTP once
                return retry if retry.ok else page
            except Exception as exc:  # noqa: BLE001 - browser missing or crashed
                msg = f"Crawl4AI unavailable ({type(exc).__name__}); using plain HTTP fetching. Run `crawl4ai-setup` to enable the browser."
                log.warning(msg)
                self.warnings.append(msg)
                self._primary = None
        return await self._fallback.fetch(url)

    async def close(self) -> None:
        if self._primary is not None:
            try:
                await self._primary.close()
            except Exception:  # noqa: BLE001
                pass


def build_fetcher(settings: Settings, clock: Callable[[], datetime] = utcnow) -> PageFetcher:
    return FallbackFetcher(settings, clock)
