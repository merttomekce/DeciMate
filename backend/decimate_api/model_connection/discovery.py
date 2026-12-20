from collections.abc import Awaitable, Callable
from os import environ

import httpx
from pydantic import ValidationError

from ..research_models import Brief
from ..product_needs import attribute_key, color_value, quantity
from .research import Source

DiscoverSources = Callable[[Brief], Awaitable[list[Source]]]

_PRODUCT = {
    "television": "televizyon", "laptop": "dizüstü bilgisayar", "monitor": "monitör",
    "headphones": "kulaklık", "smartphone": "akıllı telefon",
}
_DIMENSIONS = {"width": "genişlik", "height": "yükseklik", "depth": "derinlik"}
_COLORS = {"siyah", "beyaz", "gri", "gümüş", "mavi", "yeşil", "kırmızı", "pembe", "bej", "mor", "kahverengi", "sarı"}


def _spec_terms(brief: Brief) -> list[str]:
    terms = []
    for need in brief.requirements:
        key = attribute_key(need.name)
        if key == "color" and (color := color_value(need.value)) in _COLORS:
            terms.append(color)
        elif key in _DIMENSIONS:
            width = quantity(need.value)
            if width and width[1] == "cm" and 0 < width[0] <= 10_000:
                bound = {"at_most": "en fazla ", "at_least": "en az ", "match": ""}[need.comparison]
                terms.append(f"{_DIMENSIONS[key]} {bound}{width[0]:g} cm")
    return terms[:4]


class DiscoveryUnavailable(Exception):
    pass


def build_discovery() -> DiscoverSources | None:
    key = environ.get("DECIMATE_TAVILY_API_KEY", "").strip()
    if not key:
        return None

    async def discover(brief: Brief, source_mode: str = "all") -> list[Source]:
        product = _PRODUCT.get(brief.category) or (None if brief.category == "other" else brief.category)
        if product is None:
            return []
        query = f"{product} Türkiye satın al fiyat ürün modeli"
        if source_mode == "used":
            query += " ikinci el satılık ilan"
        if brief.min_budget_try is not None:
            query += f" en az {brief.min_budget_try} TL"
        if brief.budget_try is not None:
            query += f" en fazla {brief.budget_try} TL"
        if brief.min_screen_inches is not None:
            query += f" en az {brief.min_screen_inches:g} inç"
        query = " ".join([query, *_spec_terms(brief)])
        try:
            async with httpx.AsyncClient(timeout=12, follow_redirects=False) as client:
                response = await client.post(
                    "https://api.tavily.com/search",
                    headers={"Authorization": f"Bearer {key}"},
                    json={"query": query, "country": "turkey", "max_results": 6, "include_answer": False},
                )
                response.raise_for_status()
                results = response.json()["results"]
            if not isinstance(results, list):
                raise ValueError("Unexpected search response")
        except (httpx.HTTPError, KeyError, TypeError, ValueError):
            raise DiscoveryUnavailable from None

        sources = []
        for result in results[:6]:
            if not isinstance(result, dict):
                continue
            content, url = result.get("content"), result.get("url")
            if not isinstance(content, str) or not isinstance(url, str):
                continue
            try:
                sources.append(Source(url=url, text=content[:1800], checked=False))
            except ValidationError:
                continue
        return sources

    return discover
