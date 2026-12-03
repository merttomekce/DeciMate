"""Application container and research-run manager."""

from __future__ import annotations

import asyncio
import hashlib
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from ..agents.coordinator import PIPELINES, run_pipeline
from ..agents.toolkit import Emitter, Toolkit, finish_run
from ..api.admin_auth import AdminSessionStore
from ..config import Settings
from ..db.models import Candidate, Research, ResearchRun, make_engine, make_session_factory, utcnow
from ..discovery.http import HostLimiter, PoliteHttpClient
from ..discovery.registry import ensure_default_sources, has_enabled_sources
from ..llm.base import LLMClient
from ..llm.litellm_client import build_client
from ..llm.redact import install_log_redaction, redact
from ..llm.sessions import LLMConfig, LLMHandle, SessionStore
from ..rag import RagService, build_rag
from ..research.fetch import PageFetcher, build_fetcher
from ..research.search import SearchProvider, build_search_provider
from .context import Ctx
from .errors import BriefNotConfirmed, DomainError
from .monitoring import DbExecutionRecorder

log = logging.getLogger(__name__)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@dataclass
class AppServices:
    settings: Settings
    factory: sessionmaker[Session]
    sessions: SessionStore
    clock: Callable[[], datetime] = utcnow
    fetcher_factory: Callable[[], PageFetcher] | None = None
    http_client_factory: Callable[[], PoliteHttpClient] | None = None
    llm_client_factory: Callable[[LLMConfig], LLMClient] = build_client
    search_provider: SearchProvider | None = None  # injected in tests; otherwise built from settings per run
    rag: RagService | None = None
    host_limiter: HostLimiter = field(default_factory=HostLimiter)
    admin_sessions: AdminSessionStore = field(init=False)
    runs: RunManager = field(init=False)

    def __post_init__(self) -> None:
        self.admin_sessions = AdminSessionStore(self.settings.admin_session_ttl_minutes * 60)
        self.runs = RunManager(self)

    def make_handle(self, config: LLMConfig) -> LLMHandle:
        return LLMHandle(config, self.llm_client_factory)

    def make_fetcher(self) -> PageFetcher:
        return self.fetcher_factory() if self.fetcher_factory else build_fetcher(self.settings, self.clock)

    def make_http_client(self, *, for_admin_test: bool = False) -> PoliteHttpClient | None:
        if self.http_client_factory is not None:
            return self.http_client_factory()
        if for_admin_test or self.search_provider is None:
            return PoliteHttpClient(self.settings, limiter=self.host_limiter, clock=self.clock)
        return None


def build_services(settings: Settings) -> AppServices:
    install_log_redaction()
    engine = make_engine(settings.database_url)
    factory = make_session_factory(engine)
    with factory() as db:
        ensure_default_sources(db, utcnow())
        db.commit()
    return AppServices(settings, factory, SessionStore(settings.session_ttl_minutes * 60), rag=build_rag(settings))


class RunManager:
    def __init__(self, services: AppServices) -> None:
        self.s = services
        self._tasks: dict[str, asyncio.Task] = {}

    def is_active(self, research_id: str) -> bool:
        t = self._tasks.get(research_id)
        return t is not None and not t.done()

    async def start(self, research_id: str, task: str, handle: LLMHandle | None, urls: list[str] | None = None, focus_ids: list[str] | None = None) -> ResearchRun:
        if task not in PIPELINES:
            raise DomainError(f"Unknown research task '{task}'.", 422)
        if self.is_active(research_id):
            raise DomainError("A research run is already in progress for this session.", 409, "run_in_progress")
        with self.s.factory() as db:
            research = db.get(Research, research_id)
            if research is None:
                raise DomainError("Research session not found", 404, "not_found")
            if research.brief_confirmed_revision is None:
                raise BriefNotConfirmed()
            n = db.scalar(select(func.count()).select_from(Candidate).where(Candidate.research_id == research_id)) or 0
            if task == "initial_research" and not urls and n == 0:
                ensure_default_sources(db, self.s.clock())
                discovery_ready = self.s.settings.discovery_enabled and has_enabled_sources(db) and (self.s.http_client_factory is not None or self.s.search_provider is None)
                if not discovery_ready:
                    self._provider()  # raises 503 when neither discovery sources nor search provider are configured
            run = ResearchRun(research_id=research_id, task=task, status="running", params={"urls": urls or [], "focus_ids": focus_ids or []}, started_at=self.s.clock())
            db.add(run)
            db.commit()
            run_id = run.id
        emitter = Emitter(self.s.factory, run_id, research_id, self.s.clock)
        emitter.emit("run_started", f"Started '{task}'", "coordinator", task=task, llm_connected=handle is not None and not handle.revoked)
        self._tasks[research_id] = asyncio.create_task(self._execute(run_id, research_id, task, handle, urls or [], focus_ids or [], emitter))
        return run

    def _provider(self) -> SearchProvider:
        return self.s.search_provider or build_search_provider(self.s.settings)

    async def _execute(self, run_id: str, research_id: str, task: str, handle: LLMHandle | None, urls: list[str], focus: list[str], emitter: Emitter) -> None:
        fetcher = self.s.make_fetcher()
        http_client = self.s.make_http_client()
        recorder = DbExecutionRecorder(self.s.factory, research_id, run_id=run_id, clock=self.s.clock)
        tk = Toolkit(
            self.s.settings,
            self.s.factory,
            research_id,
            emitter,
            fetcher,
            handle,
            self.s.rag,
            self.s.search_provider,
            http_client=http_client,
            clock=self.s.clock,
            recorder=recorder,
        )
        status, error, result = "completed", None, {}
        try:
            result = await run_pipeline(tk, task, urls, focus)
        except asyncio.CancelledError:
            status, error = "cancelled", "Cancelled"
            raise
        except Exception as exc:  # noqa: BLE001
            status, error = "failed", redact(f"{type(exc).__name__}: {exc}")
            log.exception("research run failed")
        finally:
            try:
                await fetcher.close()
            except Exception:  # noqa: BLE001
                pass
            warnings = tk.warnings + getattr(fetcher, "warnings", [])
            errors = result.get("errors", [])
            stats = {**tk.stats, "warnings": warnings, "agent_errors": errors, "steps": result.get("done", []), "pages_used": tk.pages_used, "queries_used": tk.queries_used}
            if status == "completed" and errors and not tk.stats.get("evidence_added"):
                status = "failed"
            finish_run(self.s.factory, run_id, status, stats, error, self.s.clock)
            emitter.emit("run_finished", f"Run {status}", "coordinator", status=status, stats=stats)
            self._tasks.pop(research_id, None)

    async def wait(self, research_id: str) -> None:
        t = self._tasks.get(research_id)
        if t:
            await asyncio.shield(t)

    def cancel(self, research_id: str) -> bool:
        t = self._tasks.get(research_id)
        if t and not t.done():
            t.cancel()
            return True
        return False
