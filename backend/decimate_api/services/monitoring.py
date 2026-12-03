"""Structured execution recording and read models for the Admin Monitoring API.

Kept strictly separate from user-facing APIs and never stores chain-of-thought or user API keys.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import datetime
from typing import Any, Protocol

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from ..agents.coordinator import PIPELINES
from ..db.models import (
    AgentExecution,
    Candidate,
    DecisionEvent,
    Evidence,
    Research,
    ResearchRun,
    RunEvent,
    Source,
    new_id,
    utcnow,
)
from ..llm.redact import redact
from .brief_service import brief_view
from .context import Ctx
from .errors import NotFound

STEP_AGENTS: dict[str, str] = {
    "discover": "discovery",
    "specs": "technical_specification",
    "prices": "price_research",
    "reviews": "user_experience",
    "evaluate": "decision_engine",
    "investigate": "coordinator_investigate",
    "support": "decision_support",
}


def _safe_json(value: Any) -> Any:
    if value is None:
        return None
    raw = json.dumps(value, default=str)
    return json.loads(redact(raw))


class ExecutionRecorder(Protocol):
    def start_step(
        self,
        step: str,
        agent_name: str,
        input_data: dict[str, Any],
        parent_execution_id: str | None = None,
    ) -> str: ...

    def finish_step(
        self,
        exec_id: str,
        output_data: dict[str, Any],
        intermediate_results: dict[str, Any] | None = None,
        sources: list[dict[str, Any]] | None = None,
        validation: dict[str, Any] | None = None,
    ) -> None: ...

    def fail_step(
        self,
        exec_id: str,
        error: str,
        validation: dict[str, Any] | None = None,
    ) -> None: ...

    def skip_step(
        self,
        step: str,
        agent_name: str,
        reason: str,
        parent_execution_id: str | None = None,
    ) -> str: ...

    def record_standalone(
        self,
        db: Session | None,
        research_id: str,
        step: str,
        agent_name: str,
        status: str,
        input_data: dict[str, Any],
        output_data: dict[str, Any],
        validation: dict[str, Any] | None = None,
        error: str | None = None,
        duration_ms: int | None = None,
    ) -> str: ...


class DbExecutionRecorder:
    def __init__(
        self,
        factory: sessionmaker[Session],
        research_id: str,
        run_id: str | None = None,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._f = factory
        self.research_id = research_id
        self.run_id = run_id
        self._clock = clock

    def _next_seq(self, db: Session) -> int:
        q = select(func.max(AgentExecution.seq)).where(AgentExecution.research_id == self.research_id)
        if self.run_id is not None:
            q = q.where(AgentExecution.run_id == self.run_id)
        return (db.scalar(q) or 0) + 1

    def start_step(
        self,
        step: str,
        agent_name: str,
        input_data: dict[str, Any],
        parent_execution_id: str | None = None,
    ) -> str:
        with self._f() as db:
            row = AgentExecution(
                id=new_id(),
                run_id=self.run_id,
                research_id=self.research_id,
                seq=self._next_seq(db),
                step=step,
                agent_name=agent_name,
                status="running",
                parent_execution_id=parent_execution_id,
                input_data=_safe_json(input_data) or {},
                started_at=self._clock(),
            )
            db.add(row)
            db.commit()
            return row.id

    def finish_step(
        self,
        exec_id: str,
        output_data: dict[str, Any],
        intermediate_results: dict[str, Any] | None = None,
        sources: list[dict[str, Any]] | None = None,
        validation: dict[str, Any] | None = None,
    ) -> None:
        now = self._clock()
        with self._f() as db:
            row = db.get(AgentExecution, exec_id)
            if row is None:
                return
            row.status = "completed"
            row.output_data = _safe_json(output_data) or {}
            row.intermediate_results = _safe_json(intermediate_results) or {}
            row.sources = _safe_json(sources) or []
            row.validation = _safe_json(validation) or {}
            row.finished_at = now
            row.duration_ms = max(0, int((now - row.started_at).total_seconds() * 1000))
            db.commit()

    def fail_step(
        self,
        exec_id: str,
        error: str,
        validation: dict[str, Any] | None = None,
    ) -> None:
        now = self._clock()
        with self._f() as db:
            row = db.get(AgentExecution, exec_id)
            if row is None:
                return
            row.status = "failed"
            row.error = redact(error)[:2000]
            if validation is not None:
                row.validation = _safe_json(validation) or {}
            row.finished_at = now
            row.duration_ms = max(0, int((now - row.started_at).total_seconds() * 1000))
            db.commit()

    def skip_step(
        self,
        step: str,
        agent_name: str,
        reason: str,
        parent_execution_id: str | None = None,
    ) -> str:
        now = self._clock()
        with self._f() as db:
            row = AgentExecution(
                id=new_id(),
                run_id=self.run_id,
                research_id=self.research_id,
                seq=self._next_seq(db),
                step=step,
                agent_name=agent_name,
                status="skipped",
                parent_execution_id=parent_execution_id,
                input_data={},
                output_data={"reason": redact(reason)},
                started_at=now,
                finished_at=now,
                duration_ms=0,
            )
            db.add(row)
            db.commit()
            return row.id

    def record_standalone(
        self,
        db: Session | None,
        research_id: str,
        step: str,
        agent_name: str,
        status: str,
        input_data: dict[str, Any],
        output_data: dict[str, Any],
        validation: dict[str, Any] | None = None,
        error: str | None = None,
        duration_ms: int | None = None,
    ) -> str:
        now = self._clock()

        def _write(session: Session) -> str:
            seq = (
                session.scalar(select(func.max(AgentExecution.seq)).where(AgentExecution.research_id == research_id))
                or 0
            ) + 1
            row = AgentExecution(
                id=new_id(),
                run_id=None,
                research_id=research_id,
                seq=seq,
                step=step,
                agent_name=agent_name,
                status=status,
                input_data=_safe_json(input_data) or {},
                output_data=_safe_json(output_data) or {},
                validation=_safe_json(validation) or {},
                error=redact(error)[:2000] if error else None,
                started_at=now,
                finished_at=now,
                duration_ms=duration_ms,
            )
            session.add(row)
            session.flush()
            return row.id

        if db is not None:
            return _write(db)
        with self._f() as own_db:
            eid = _write(own_db)
            own_db.commit()
            return eid


def _execution_dict(row: AgentExecution) -> dict[str, Any]:
    return {
        "id": row.id,
        "run_id": row.run_id,
        "research_id": row.research_id,
        "seq": row.seq,
        "step": row.step,
        "agent_name": row.agent_name,
        "status": row.status,
        "parent_execution_id": row.parent_execution_id,
        "input_data": row.input_data or {},
        "output_data": row.output_data or {},
        "intermediate_results": row.intermediate_results or {},
        "sources": row.sources or [],
        "validation": row.validation or {},
        "error": row.error,
        "started_at": row.started_at,
        "finished_at": row.finished_at,
        "duration_ms": row.duration_ms,
    }


def admin_overview(db: Session) -> dict[str, Any]:
    sessions_total = db.scalar(select(func.count()).select_from(Research)) or 0
    runs_total = db.scalar(select(func.count()).select_from(ResearchRun)) or 0
    runs_running = db.scalar(select(func.count()).select_from(ResearchRun).where(ResearchRun.status == "running")) or 0
    runs_failed = db.scalar(select(func.count()).select_from(ResearchRun).where(ResearchRun.status == "failed")) or 0
    pending_candidates = db.scalar(select(func.count()).select_from(Candidate).where(Candidate.state == "pending")) or 0
    sources_total = db.scalar(select(func.count()).select_from(Source)) or 0
    sources_enabled = db.scalar(select(func.count()).select_from(Source).where(Source.enabled.is_(True))) or 0
    sources_blocked = db.scalar(select(func.count()).select_from(Source).where(Source.status == "blocked")) or 0
    failed_execs = list(
        db.scalars(
            select(AgentExecution)
            .where(AgentExecution.status == "failed")
            .order_by(AgentExecution.started_at.desc())
            .limit(15)
        )
    )
    recent_runs = list(db.scalars(select(ResearchRun).order_by(ResearchRun.started_at.desc()).limit(10)))
    return {
        "counts": {
            "sessions": sessions_total,
            "runs_total": runs_total,
            "runs_running": runs_running,
            "runs_failed": runs_failed,
            "pending_candidates": pending_candidates,
            "failed_executions": len(failed_execs),
            "sources_total": sources_total,
            "sources_enabled": sources_enabled,
            "sources_blocked": sources_blocked,
        },
        "recent_failures": [_execution_dict(e) for e in failed_execs],
        "recent_runs": [
            {
                "id": r.id,
                "research_id": r.research_id,
                "task": r.task,
                "status": r.status,
                "error": r.error,
                "stats": r.stats or {},
                "started_at": r.started_at,
                "finished_at": r.finished_at,
            }
            for r in recent_runs
        ],
    }


def admin_list_sessions(db: Session) -> list[dict[str, Any]]:
    rows = list(db.scalars(select(Research).order_by(Research.updated_at.desc())))
    out: list[dict[str, Any]] = []
    for r in rows:
        cands = list(db.scalars(select(Candidate.state).where(Candidate.research_id == r.id)))
        counts: dict[str, int] = {}
        for st in cands:
            counts[st] = counts.get(st, 0) + 1
        latest_run = db.scalar(
            select(ResearchRun).where(ResearchRun.research_id == r.id).order_by(ResearchRun.started_at.desc())
        )
        failed_steps = (
            db.scalar(
                select(func.count())
                .select_from(AgentExecution)
                .where(AgentExecution.research_id == r.id, AgentExecution.status == "failed")
            )
            or 0
        )
        out.append(
            {
                "id": r.id,
                "title": r.title,
                "category": r.category,
                "brief_confirmed": r.brief_confirmed_revision is not None,
                "brief_revision": r.brief_revision,
                "candidate_counts": counts,
                "total_candidates": len(cands),
                "failed_executions": failed_steps,
                "latest_run": None
                if latest_run is None
                else {
                    "id": latest_run.id,
                    "task": latest_run.task,
                    "status": latest_run.status,
                    "started_at": latest_run.started_at,
                    "finished_at": latest_run.finished_at,
                },
                "created_at": r.created_at,
                "updated_at": r.updated_at,
            }
        )
    return out


def admin_session_detail(ctx: Ctx, research_id: str) -> dict[str, Any]:
    r = ctx.db.get(Research, research_id)
    if r is None:
        raise NotFound("Research session")
    runs = list(
        ctx.db.scalars(
            select(ResearchRun).where(ResearchRun.research_id == research_id).order_by(ResearchRun.started_at.desc())
        )
    )
    execs = list(
        ctx.db.scalars(
            select(AgentExecution)
            .where(AgentExecution.research_id == research_id)
            .order_by(AgentExecution.started_at.desc(), AgentExecution.seq.desc())
        )
    )
    decisions = list(
        ctx.db.scalars(select(DecisionEvent).where(DecisionEvent.research_id == research_id).order_by(DecisionEvent.seq))
    )
    cands = list(ctx.db.scalars(select(Candidate).where(Candidate.research_id == research_id)))
    return {
        "session": {
            "id": r.id,
            "title": r.title,
            "category": r.category,
            "brief_confirmed": r.brief_confirmed_revision is not None,
            "brief_revision": r.brief_revision,
            "created_at": r.created_at,
            "updated_at": r.updated_at,
        },
        "brief": brief_view(ctx, r),
        "candidates": [
            {"id": c.id, "name": c.name, "state": c.state, "discovered_via": c.discovered_via} for c in cands
        ],
        "runs": [
            {
                "id": run.id,
                "task": run.task,
                "status": run.status,
                "params": run.params or {},
                "stats": run.stats or {},
                "error": run.error,
                "started_at": run.started_at,
                "finished_at": run.finished_at,
            }
            for run in runs
        ],
        "executions": [_execution_dict(e) for e in execs],
        "decision_trace": [
            {
                "id": d.id,
                "seq": d.seq,
                "candidate_id": d.candidate_id,
                "kind": d.kind,
                "actor": d.actor,
                "from_state": d.from_state,
                "to_state": d.to_state,
                "reason": d.reason,
                "requirement_ids": d.requirement_ids,
                "evidence_ids": d.evidence_ids,
                "created_at": d.created_at,
            }
            for d in decisions
        ],
    }


def admin_run_workflow(db: Session, run_id: str) -> dict[str, Any]:
    run = db.get(ResearchRun, run_id)
    if run is None:
        raise NotFound("Research run")
    execs = list(
        db.scalars(
            select(AgentExecution)
            .where(AgentExecution.run_id == run_id)
            .order_by(AgentExecution.seq, AgentExecution.started_at)
        )
    )
    events = list(db.scalars(select(RunEvent).where(RunEvent.run_id == run_id).order_by(RunEvent.id)))
    by_step: dict[str, AgentExecution] = {}
    for ex in execs:
        by_step[ex.step] = ex

    pipeline_steps = PIPELINES.get(run.task, [])
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []

    coord_exec = by_step.get("coordinator")
    coord_status = (
        coord_exec.status
        if coord_exec
        else ("running" if run.status == "running" else "completed" if execs else "pending")
    )
    nodes.append(
        {
            "id": "node:coordinator",
            "execution_id": coord_exec.id if coord_exec else None,
            "step": "coordinator",
            "agent_name": "coordinator",
            "status": coord_status,
            "seq": 0,
            "input_data": coord_exec.input_data if coord_exec else (run.params or {}),
            "output_data": coord_exec.output_data if coord_exec else {"task": run.task, "status": run.status},
            "intermediate_results": coord_exec.intermediate_results if coord_exec else {},
            "sources": coord_exec.sources if coord_exec else [],
            "validation": coord_exec.validation if coord_exec else {},
            "error": coord_exec.error if coord_exec else run.error,
            "started_at": coord_exec.started_at if coord_exec else run.started_at,
            "finished_at": coord_exec.finished_at if coord_exec else run.finished_at,
            "duration_ms": coord_exec.duration_ms if coord_exec else None,
        }
    )

    prev_id = "node:coordinator"
    active_node_id: str | None = None
    for idx, step in enumerate(pipeline_steps, start=1):
        ex = by_step.get(step)
        node_id = f"node:{step}"
        agent_name = ex.agent_name if ex else STEP_AGENTS.get(step, step)
        status = ex.status if ex else "pending"
        if status == "running":
            active_node_id = node_id
        nodes.append(
            {
                "id": node_id,
                "execution_id": ex.id if ex else None,
                "step": step,
                "agent_name": agent_name,
                "status": status,
                "seq": ex.seq if ex else idx,
                "input_data": ex.input_data if ex else {},
                "output_data": ex.output_data if ex else {},
                "intermediate_results": ex.intermediate_results if ex else {},
                "sources": ex.sources if ex else [],
                "validation": ex.validation if ex else {},
                "error": ex.error if ex else None,
                "started_at": ex.started_at if ex else None,
                "finished_at": ex.finished_at if ex else None,
                "duration_ms": ex.duration_ms if ex else None,
            }
        )
        edges.append(
            {
                "id": f"{prev_id}->{node_id}",
                "source": prev_id,
                "target": node_id,
                "label": f"step {idx}: {step}",
                "status": status,
            }
        )
        edges.append(
            {
                "id": f"coord->{node_id}",
                "source": "node:coordinator",
                "target": node_id,
                "label": "routes",
                "status": status,
            }
        )
        prev_id = node_id

    return {
        "run": {
            "id": run.id,
            "research_id": run.research_id,
            "task": run.task,
            "status": run.status,
            "params": run.params or {},
            "stats": run.stats or {},
            "error": run.error,
            "started_at": run.started_at,
            "finished_at": run.finished_at,
        },
        "active_node_id": active_node_id,
        "nodes": nodes,
        "edges": edges,
        "executions": [_execution_dict(e) for e in execs],
        "events": [
            {
                "id": ev.id,
                "type": ev.type,
                "agent": ev.agent,
                "message": ev.message,
                "data": ev.data or {},
                "created_at": ev.created_at,
            }
            for ev in events
        ],
    }


def admin_execution_detail(db: Session, run_id: str, execution_id: str) -> dict[str, Any]:
    row = db.get(AgentExecution, execution_id)
    if row is None or row.run_id != run_id:
        raise NotFound("Agent execution")
    return _execution_dict(row)
