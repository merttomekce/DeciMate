"""Replaceable search providers. The pipeline only sees ``SearchProvider``."""

from __future__ import annotations

from typing import Protocol

import httpx

from ..config import Settings
from ..llm.redact import redact
from ..services.errors import DomainError
from .types import SearchResult


class SearchError(Exception):
    pass


class SearchProvider(Protocol):
    name: str

    async def search(self, query: str, max_results: int = 8) -> list[SearchResult]: ...


class TavilySearch:
    name = "tavily"

    def __init__(self, api_key: str, country: str = "tr", client: httpx.AsyncClient | None = None) -> None:
        self._key, self._country, self._client = api_key, country, client

    async def search(self, query: str, max_results: int = 8) -> list[SearchResult]:
        payload = {"query": query, "max_results": max_results, "search_depth": "basic", "include_answer": False}
        if self._country:
            payload["country"] = {"tr": "turkey"}.get(self._country.lower(), self._country)
        try:
            async with (self._client or httpx.AsyncClient(timeout=30)) as c:
                r = await c.post("https://api.tavily.com/search", json=payload, headers={"Authorization": f"Bearer {self._key}"})
                r.raise_for_status()
        except httpx.HTTPError as exc:
            raise SearchError(redact(f"Tavily request failed: {exc}")) from None
        return [SearchResult(url=x["url"], title=x.get("title", ""), snippet=x.get("content", ""), provider=self.name) for x in r.json().get("results", []) if x.get("url")]


class SearxngSearch:
    name = "searxng"

    def __init__(self, base_url: str, language: str = "tr", client: httpx.AsyncClient | None = None) -> None:
        self._base, self._lang, self._client = base_url.rstrip("/"), language, client

    async def search(self, query: str, max_results: int = 8) -> list[SearchResult]:
        try:
            async with (self._client or httpx.AsyncClient(timeout=30)) as c:
                r = await c.get(f"{self._base}/search", params={"q": query, "format": "json", "language": self._lang})
                r.raise_for_status()
                data = r.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise SearchError(f"SearXNG request failed: {exc}") from None
        return [SearchResult(url=x["url"], title=x.get("title", ""), snippet=x.get("content", ""), provider=self.name) for x in data.get("results", [])[:max_results] if x.get("url")]


def build_search_provider(settings: Settings) -> SearchProvider:
    if settings.search_provider == "tavily":
        if not settings.tavily_api_key:
            raise DomainError("DECIMATE_SEARCH_PROVIDER=tavily requires DECIMATE_TAVILY_API_KEY.", 503, "search_not_configured")
        return TavilySearch(settings.tavily_api_key, settings.search_country)
    if settings.search_provider == "searxng":
        if not settings.searxng_url:
            raise DomainError("DECIMATE_SEARCH_PROVIDER=searxng requires DECIMATE_SEARXNG_URL.", 503, "search_not_configured")
        return SearxngSearch(settings.searxng_url, settings.search_country)
    raise DomainError("No search provider is configured. Set DECIMATE_SEARCH_PROVIDER to 'tavily' or 'searxng' (see .env.example); you can still add product URLs directly.", 503, "search_not_configured")
