"""Shared tools for agents: bounded search/fetch, extraction+persistence, RAG indexing and
progress events. Agents never touch the database or the network directly."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from ..config import Settings
from ..db.models import Candidate, Evidence, ResearchRun, RunEvent, utcnow
from ..discovery.http import PoliteHttpClient
from ..llm.base import LLMClient, LLMUnavailable
from ..llm.redact import redact
from ..llm.sessions import LLMHandle
from ..rag import RagService, RagUnavailable
from ..research.extract import extract_page
from ..research.fetch import PageFetcher
from ..research.search import SearchError, SearchProvider, build_search_provider
from ..research.sources import classify_url
from ..research.store import PersistStats, persist_products
from ..research.types import FetchedPage, SearchResult
from ..services.context import Ctx
from ..services.errors import DomainError

log = logging.getLogger(__name__)


class Emitter:
    """Persists progress events; the SSE endpoint replays and tails them."""

    def __init__(self, factory: sessionmaker[Session], run_id: str, research_id: str, clock: Callable[[], datetime] = utcnow) -> None:
        self._f, self.run_id, self.research_id, self._clock = factory, run_id, research_id, clock

    def emit(self, type_: str, message: str = "", agent: str | None = None, **data: Any) -> None:
        with self._f() as db:
            db.add(RunEvent(run_id=self.run_id, research_id=self.research_id, type=type_, agent=agent, message=redact(message)[:2000], data=_clean(data), created_at=self._clock()))
            db.commit()


def _clean(d: dict[str, Any]) -> dict[str, Any]:
    import json

    return json.loads(json.dumps(d, default=str))


@dataclass
class Toolkit:
    settings: Settings
    factory: sessionmaker[Session]
    research_id: str
    emitter: Emitter
    fetcher: PageFetcher
    llm_handle: LLMHandle | None = None
    rag: RagService | None = None
    search_provider: SearchProvider | None = None
    http_client: PoliteHttpClient | None = None
    clock: Callable[[], datetime] = utcnow
    recorder: Any = None
    queries_used: int = 0
    pages_used: int = 0
    warnings: list[str] = field(default_factory=list)
    stats: dict[str, int] = field(default_factory=dict)
    step_sources: list[dict[str, Any]] = field(default_factory=list)
    step_rejected: int = 0
    step_failed_pages: int = 0
    _cache: dict[str, FetchedPage] = field(default_factory=dict)
    _rag_off: bool = False
    _sem: asyncio.Semaphore = field(default_factory=lambda: asyncio.Semaphore(3))

    def begin_step_trace(self) -> None:
        self.step_sources = []
        self.step_rejected = 0
        self.step_failed_pages = 0

    # --- plumbing -------------------------------------------------------------------
    @contextmanager
    def ctx(self) -> Iterator[Ctx]:
        db = self.factory()
        try:
            yield Ctx(db, self.settings, self.clock)
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    @property
    def llm(self) -> LLMClient | None:
        if self.llm_handle is None:
            return None
        try:
            return self.llm_handle.client()
        except LLMUnavailable:
            return None

    def bump(self, key: str, n: int = 1) -> None:
        self.stats[key] = self.stats.get(key, 0) + n

    def warn(self, msg: str, agent: str | None = None) -> None:
        msg = redact(msg)
        if msg not in self.warnings:
            self.warnings.append(msg)
            self.emitter.emit("warning", msg, agent)

    # --- search / fetch -------------------------------------------------------------
    async def search(self, query: str, agent: str | None = None) -> list[SearchResult]:
        if self.queries_used >= self.settings.max_search_queries * 6:  # hard stop for the whole run
            return []
        if self.search_provider is None:
            try:
                self.search_provider = build_search_provider(self.settings)
            except DomainError as exc:
                self.warn(exc.message, agent)
                return []
        self.queries_used += 1
        self.bump("queries")
        try:
            res = await self.search_provider.search(query, self.settings.max_results_per_query)
        except SearchError as exc:
            self.warn(str(exc), agent)
            return []
        self.emitter.emit("progress", f"Search: {query} ({len(res)} results)", agent, query=query, results=len(res))
        return res

    def _recent_evidence(self, url: str) -> bool:
        with self.ctx() as c:
            cutoff = c.now - timedelta(hours=self.settings.evidence_reuse_hours)
            return c.db.scalar(select(Evidence.id).where(Evidence.research_id == self.research_id, Evidence.source_url == url, Evidence.retrieved_at >= cutoff).limit(1)) is not None

    async def process_url(self, url: str, category: str | None, agent: str, *, only_candidate_id: str | None = None, provided_by_user: bool = False, via: str = "research", force: bool = False) -> PersistStats | None:
        """Fetch -> extract -> validate -> normalize -> attach to the right product -> store -> index."""
        if url in self._cache and not force:
            return None
        if not force and not provided_by_user and self._recent_evidence(url):
            self.bump("urls_reused")
            self.emitter.emit("progress", f"Reusing stored evidence for {url}", agent, url=url, reused=True)
            return None
        if self.pages_used >= self.settings.max_pages_per_run and not provided_by_user:
            self.warn("Page budget for this run is exhausted; remaining sources were skipped.", agent)
            return None
        self.pages_used += 1
        async with self._sem:
            page = await self.fetcher.fetch(url)
        self._cache[url] = page
        self.bump("pages_fetched")
        if not page.ok:
            self.bump("pages_failed")
            self.step_failed_pages += 1
            self.step_sources.append({"url": url, "ok": False, "error": page.error})
            self.emitter.emit("progress", f"Could not retrieve {url}: {page.error}", agent, url=url, ok=False)
            return None
        res = await extract_page(page, self.llm, category, self.settings.page_text_limit)
        for w in res.warnings:
            self.warn(w, agent)
        self.bump("claims_rejected_unverified", res.rejected)
        self.step_rejected += res.rejected
        with self.ctx() as c:
            research = c.research(self.research_id)
            cand = c.db.get(Candidate, only_candidate_id) if only_candidate_id else None
            st = persist_products(c, research, page, res.products, via=via, provided_by_user=provided_by_user, allow_new_candidates=only_candidate_id is None, only_candidate=cand)
            names = {x.id: x.name for x in c.db.scalars(select(Candidate).where(Candidate.research_id == self.research_id))}
            rows = [c.db.get(Evidence, i) for i in st.new_evidence_ids]
            host_type = classify_url(page.final_url, any(p.offers for p in res.products))[0].value
        self.bump("candidates_created", st.candidates_created)
        self.bump("evidence_added", st.evidence_added)
        self.step_sources.append(
            {
                "url": page.final_url,
                "ok": True,
                "source_type": host_type,
                "products_found": len(res.products),
                "evidence_added": st.evidence_added,
                "evidence_ids": st.new_evidence_ids,
                "retrieved_at": page.retrieved_at.isoformat(),
            }
        )
        self.emitter.emit("progress", f"{url}: {len(res.products)} product(s), {st.evidence_added} claim(s) stored", agent, url=url, ok=True, **{"candidates_created": st.candidates_created, "rejected_unverified": res.rejected})
        await self._index(rows, names, page, st, host_type)
        return st

    async def _index(self, rows: list[Evidence | None], names: dict[str, str], page: FetchedPage, st: PersistStats, source_type: str) -> None:
        if self.rag is None or self._rag_off:
            return
        rows = [r for r in rows if r is not None]
        try:
            await self.rag.index_evidence(rows, names)
            if len(st.candidate_ids) <= 1 and page.text:
                cid = st.candidate_ids[0] if st.candidate_ids else None
                await self.rag.index_page(self.research_id, cid, names.get(cid or ""), page.final_url, source_type, page.retrieved_at, page.text)
            with self.ctx() as c:
                for r in rows:
                    db_row = c.db.get(Evidence, r.id)
                    if db_row:
                        db_row.indexed = True
        except RagUnavailable as exc:
            self._rag_off = True
            self.warn(f"RAG indexing disabled for this run: {exc}")
        except Exception as exc:  # noqa: BLE001 - indexing must never break research
            self._rag_off = True
            self.warn(f"RAG indexing failed: {redact(str(exc))[:200]}")


def finish_run(factory: sessionmaker[Session], run_id: str, status: str, stats: dict[str, Any], error: str | None = None, clock: Callable[[], datetime] = utcnow) -> None:
    with factory() as db:
        run = db.get(ResearchRun, run_id)
        if run:
            run.status, run.stats, run.error, run.finished_at = status, _clean(stats), redact(error)[:2000] if error else None, clock()
            db.commit()
