"""Candidate discovery: turn the confirmed brief into search queries, collect URLs from the
search adapter and the user, and extract an initial pool of ~6-10 candidates."""

from __future__ import annotations

import asyncio
from urllib.parse import urlparse

from pydantic import BaseModel, Field
from sqlalchemy import func, select

from ..db.models import Candidate
from ..discovery.engine import run_source_discovery
from ..discovery.registry import ensure_default_sources, has_enabled_sources
from ..domain.enums import Operator, RequirementKind
from ..llm.base import LLMError, LLMUnavailable
from ..research.sources import classify_url
from ..services.decision_service import active_requirements
from .toolkit import Toolkit

AGENT = "discovery"


class _Queries(BaseModel):
    queries: list[str] = Field(default_factory=list)


def deterministic_queries(category: str, usage: list[str], price: float | None, min_size: float | None, year: int, limit: int) -> list[str]:
    use = " ".join(u for u in usage if u.islower())[:40]
    qs = [f"en iyi {category} {use} {year}".replace("  ", " ").strip()]
    if price:
        qs.append(f"{category} {int(price)} TL altı en iyi modeller")
    qs.append(f"best {category} {('for ' + use) if use else ''} {year} review".replace("  ", " "))
    if min_size:
        qs.append(f"{int(min_size)} inç {category} fiyat teknik özellikler")
    return list(dict.fromkeys(qs))[:limit]


async def plan_queries(tk: Toolkit) -> list[str]:
    with tk.ctx() as c:
        r = c.research(tk.research_id)
        reqs = active_requirements(c, r.id)
        category, usage, year = r.category or "product", list(r.usage or []), c.now.year
        price = next((q.value for q in reqs if q.attribute == "price_try" and q.operator == Operator.LTE.value and q.kind == RequirementKind.HARD.value), None)
        size = next((q.value for q in reqs if q.attribute == "screen_size_in" and q.operator == Operator.GTE.value), None)
        brief_text = "; ".join(f"{q.kind}: {q.label} {q.operator} {q.value}" for q in reqs)
    limit = tk.settings.max_search_queries
    base = deterministic_queries(category, usage, price, size, year, limit)
    llm = tk.llm
    if llm is None:
        return base
    try:
        out = await llm.complete_json(
            f"Write up to {limit} web search queries that find specific, currently sold {category} models in Turkey matching the brief (mix Turkish and English). "
            "Queries must be plain search strings, no operators.", f"Brief: {brief_text}\nUsage: {usage}", _Queries)
        qs = [q.strip() for q in out.queries if 4 < len(q.strip()) < 120][:limit]
        return list(dict.fromkeys(qs + base))[:limit] or base
    except (LLMError, LLMUnavailable):
        return base


def _rank(url: str) -> int:
    t, _ = classify_url(url)
    host = urlparse(url).hostname or ""
    return {"manufacturer": 0, "retailer": 0 if host.endswith(".tr") or "trendyol" in host or "hepsiburada" in host else 1, "review": 2}.get(t.value, 3)


def count_candidates(tk: Toolkit) -> int:
    with tk.ctx() as c:
        return c.db.scalar(select(func.count()).select_from(Candidate).where(Candidate.research_id == tk.research_id)) or 0


async def run_discovery(tk: Toolkit, user_urls: list[str]) -> dict[str, int]:
    with tk.ctx() as c:
        category = c.research(tk.research_id).category
    tk.emitter.emit("progress", "Starting automated product discovery", AGENT)
    for url in user_urls:
        await tk.process_url(url, category, AGENT, provided_by_user=True, via="user_url", force=True)
    if user_urls and not (count_candidates(tk) < tk.settings.target_candidates_min):
        return dict(tk.stats)

    with tk.ctx() as c:
        ensure_default_sources(c.db, c.now)
        sources_available = has_enabled_sources(c.db)

    if tk.settings.discovery_enabled and tk.http_client is not None and sources_available:
        await run_source_discovery(tk, http_client=tk.http_client)

    can_fallback_search = tk.search_provider is not None or tk.settings.search_provider != "none"
    if count_candidates(tk) < tk.settings.target_candidates_min and can_fallback_search:
        queries = await plan_queries(tk)
        tk.emitter.emit("progress", f"Planned {len(queries)} search queries", AGENT, queries=queries)
        seen: set[str] = set()
        for q in queries:
            if count_candidates(tk) >= tk.settings.target_candidates_max:
                break
            results = await tk.search(q, AGENT)
            urls = [r.url for r in sorted(results, key=lambda r: _rank(r.url)) if r.url not in seen][:5]
            seen.update(urls)
            await asyncio.gather(*(tk.process_url(u, category, AGENT) for u in urls))
            if count_candidates(tk) >= tk.settings.target_candidates_min and tk.pages_used >= 8:
                break

    n = count_candidates(tk)
    tk.emitter.emit("progress", f"Discovery finished with {n} candidate(s)", AGENT, candidates=n)
    if n < tk.settings.target_candidates_min:
        tk.warn(
            f"Only {n} candidate(s) were found (target {tk.settings.target_candidates_min}-{tk.settings.target_candidates_max}). "
            "Check website source availability or broaden your requirements.",
            AGENT,
        )
    return dict(tk.stats)
