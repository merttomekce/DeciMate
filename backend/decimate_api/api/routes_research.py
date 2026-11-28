from __future__ import annotations

import asyncio
import json
from typing import Any
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from ..db.models import Research, ResearchRun, RunEvent
from ..services.context import Ctx
from ..services.errors import DomainError, NotFound
from ..services.runs import AppServices
from .deps import Identity, get_ctx, identity, research_of, services
from .schemas import ResearchStart, RunOut, UrlsIn

router = APIRouter(prefix="/api/v1/sessions/{session_id}/research", tags=["research"])

TERMINAL_STATUSES = {"completed", "failed", "cancelled"}

_STAGE_LABELS: dict[str, str] = {
    "discovery": "Discovering candidate products",
    "technical_specification": "Checking product specifications",
    "price_research": "Checking current prices",
    "user_experience": "Reviewing user feedback",
    "decision_engine": "Evaluating products against your requirements",
    "decision_support": "Preparing product comparisons",
    "coordinator": "Updating research progress",
}


def _validate_urls(urls: list[str]) -> list[str]:
    clean: list[str] = []
    for raw in urls:
        u = raw.strip()
        if not u:
            continue
        parsed = urlparse(u)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise DomainError(f"Invalid URL '{raw}'. URLs must use http or https.", 422, "invalid_url")
        clean.append(u)
    return clean


def _user_summary(run: ResearchRun) -> dict[str, Any]:
    raw = run.stats or {}
    return {
        "candidates_found": int(raw.get("candidates_created", 0)),
        "evidence_collected": int(raw.get("evidence_added", 0)),
    }


def _run_out(run: ResearchRun) -> RunOut:
    return RunOut(
        id=run.id,
        research_id=run.research_id,
        task=run.task,
        status=run.status,
        summary=_user_summary(run),
        started_at=run.started_at,
        finished_at=run.finished_at,
    )


def _user_sse_event(ev: RunEvent) -> tuple[str, dict[str, Any]] | None:
    """Project internal run events into concise, user-safe stage updates."""
    if ev.type == "run_started":
        return (
            "run_started",
            {
                "id": ev.id,
                "run_id": ev.run_id,
                "type": "run_started",
                "message": "Product research started.",
                "created_at": ev.created_at.isoformat(),
            },
        )
    if ev.type == "run_finished":
        status_val = (ev.data or {}).get("status", "completed")
        msg = "Research completed." if status_val == "completed" else f"Research {status_val}."
        return (
            "run_finished",
            {
                "id": ev.id,
                "run_id": ev.run_id,
                "type": "run_finished",
                "status": status_val,
                "message": msg,
                "created_at": ev.created_at.isoformat(),
            },
        )
    if ev.type == "agent_started" and ev.agent in _STAGE_LABELS:
        return (
            "progress",
            {
                "id": ev.id,
                "run_id": ev.run_id,
                "type": "progress",
                "message": _STAGE_LABELS[ev.agent],
                "created_at": ev.created_at.isoformat(),
            },
        )
    if ev.type == "progress" and ev.agent == "decision_engine":
        return (
            "progress",
            {
                "id": ev.id,
                "run_id": ev.run_id,
                "type": "progress",
                "message": "Evaluated candidates against your requirements.",
                "created_at": ev.created_at.isoformat(),
            },
        )
    return None


@router.post("", response_model=RunOut, status_code=status.HTTP_202_ACCEPTED)
async def start_research(
    body: ResearchStart,
    research: Research = Depends(research_of),
    ident: Identity = Depends(identity),
    svc: AppServices = Depends(services),
) -> RunOut:
    urls = _validate_urls(body.urls)
    run = await svc.runs.start(research.id, body.task, ident.session.handle, urls, body.candidate_ids)
    return _run_out(run)


@router.post("/urls", response_model=RunOut, status_code=status.HTTP_202_ACCEPTED)
async def add_research_urls(
    body: UrlsIn,
    research: Research = Depends(research_of),
    ident: Identity = Depends(identity),
    svc: AppServices = Depends(services),
) -> RunOut:
    urls = _validate_urls(body.urls)
    if not urls:
        raise DomainError("At least one valid URL is required.", 422, "urls_required")
    run = await svc.runs.start(research.id, "add_urls", ident.session.handle, urls, [])
    return _run_out(run)


@router.get("", response_model=list[RunOut])
def list_runs(research: Research = Depends(research_of), ctx: Ctx = Depends(get_ctx)) -> list[RunOut]:
    rows = ctx.db.scalars(
        select(ResearchRun).where(ResearchRun.research_id == research.id).order_by(ResearchRun.started_at.desc())
    )
    return [_run_out(r) for r in rows]


@router.get("/stream")
async def stream_research(
    request: Request,
    run_id: str | None = None,
    after_id: int = 0,
    research: Research = Depends(research_of),
    svc: AppServices = Depends(services),
) -> StreamingResponse:
    header_last = request.headers.get("last-event-id")
    cursor = after_id
    if header_last and header_last.isdigit():
        cursor = max(cursor, int(header_last))

    research_id = research.id

    async def event_gen():
        nonlocal cursor, run_id
        with svc.factory() as db:
            if run_id:
                run = db.get(ResearchRun, run_id)
                if run is None or run.research_id != research_id:
                    yield f"event: error\ndata: {json.dumps({'message': 'Run not found'})}\n\n"
                    return
            else:
                run = db.scalar(
                    select(ResearchRun)
                    .where(ResearchRun.research_id == research_id)
                    .order_by(ResearchRun.started_at.desc())
                )
                if run is None:
                    yield f"event: idle\ndata: {json.dumps({'message': 'No research run yet'})}\n\n"
                    return
                run_id = run.id

        while True:
            if await request.is_disconnected():
                break
            with svc.factory() as db:
                events = list(
                    db.scalars(
                        select(RunEvent)
                        .where(RunEvent.run_id == run_id, RunEvent.id > cursor)
                        .order_by(RunEvent.id)
                    )
                )
                run_row = db.get(ResearchRun, run_id)
                run_status = run_row.status if run_row else "completed"

            for ev in events:
                cursor = ev.id
                projected = _user_sse_event(ev)
                if projected is not None:
                    ev_name, payload = projected
                    yield f"id: {ev.id}\nevent: {ev_name}\ndata: {json.dumps(payload)}\n\n"

            if run_status in TERMINAL_STATUSES and not events:
                break
            await asyncio.sleep(0.2)

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/{run_id}")
def get_run(
    run_id: str,
    research: Research = Depends(research_of),
    ctx: Ctx = Depends(get_ctx),
) -> dict[str, Any]:
    run = ctx.db.get(ResearchRun, run_id)
    if run is None or run.research_id != research.id:
        raise NotFound("Research run")
    events = list(ctx.db.scalars(select(RunEvent).where(RunEvent.run_id == run.id).order_by(RunEvent.id)))
    stages = []
    for e in events:
        projected = _user_sse_event(e)
        if projected is not None:
            _, payload = projected
            stages.append(payload)
    return {
        **_run_out(run).model_dump(mode="json"),
        "stages": stages,
    }


@router.post("/{run_id}/cancel")
def cancel_run(
    run_id: str,
    research: Research = Depends(research_of),
    ctx: Ctx = Depends(get_ctx),
    svc: AppServices = Depends(services),
) -> dict[str, bool]:
    run = ctx.db.get(ResearchRun, run_id)
    if run is None or run.research_id != research.id:
        raise NotFound("Research run")
    return {"cancelled": svc.runs.cancel(research.id)}
