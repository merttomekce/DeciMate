"""Access-controlled Admin Monitoring API.

Completely separate from regular user endpoints. Exposes agent workflows, execution
inputs/outputs, validation counts, errors, and trace timelines without exposing chain-of-thought.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.models import ResearchRun, RunEvent, Source, SourceRun
from ..discovery import engine as discovery_engine
from ..discovery import registry as source_registry
from ..discovery.adapters import list_adapters
from ..services import monitoring
from ..services.context import Ctx
from ..services.errors import NotFound
from ..services.runs import AppServices
from .admin_auth import (
    ADMIN_COOKIE,
    AdminSession,
    clear_admin_cookie,
    require_admin,
    set_admin_cookie,
    verify_admin_credentials,
)
from .deps import get_ctx, get_db, services
from .schemas import AdminLoginIn, SourceCreateIn, SourceTestIn, SourceUpdateIn

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])

TERMINAL_STATUSES = {"completed", "failed", "cancelled"}


@router.post("/auth/login")
def admin_login(
    body: AdminLoginIn,
    response: Response,
    svc: AppServices = Depends(services),
) -> dict[str, Any]:
    username = verify_admin_credentials(
        svc.settings,
        token=body.token,
        username=body.username,
        password=body.password,
    )
    sess = svc.admin_sessions.create(username)
    set_admin_cookie(response, svc.settings, sess.sid)
    return {"authenticated": True, "username": username}


@router.post("/auth/logout")
def admin_logout(
    request: Request,
    response: Response,
    svc: AppServices = Depends(services),
) -> dict[str, bool]:
    svc.admin_sessions.delete(request.cookies.get(ADMIN_COOKIE))
    clear_admin_cookie(response, svc.settings)
    return {"authenticated": False}


@router.get("/auth/me")
def admin_me(admin: AdminSession = Depends(require_admin)) -> dict[str, Any]:
    return {"authenticated": True, "username": admin.username}


@router.get("/overview")
def get_admin_overview(
    _: AdminSession = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return monitoring.admin_overview(db)


@router.get("/sessions")
def get_admin_sessions(
    _: AdminSession = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    return monitoring.admin_list_sessions(db)


@router.get("/sessions/{session_id}")
def get_admin_session_detail(
    session_id: str,
    _: AdminSession = Depends(require_admin),
    ctx: Ctx = Depends(get_ctx),
) -> dict[str, Any]:
    return monitoring.admin_session_detail(ctx, session_id)


@router.get("/runs/{run_id}/workflow")
def get_admin_run_workflow(
    run_id: str,
    _: AdminSession = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return monitoring.admin_run_workflow(db, run_id)


@router.get("/runs/{run_id}/executions/{execution_id}")
def get_admin_execution_detail(
    run_id: str,
    execution_id: str,
    _: AdminSession = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return monitoring.admin_execution_detail(db, run_id, execution_id)


@router.get("/runs/{run_id}/stream")
async def stream_admin_run(
    run_id: str,
    request: Request,
    after_id: int = 0,
    _: AdminSession = Depends(require_admin),
    svc: AppServices = Depends(services),
) -> StreamingResponse:
    with svc.factory() as db:
        run = db.get(ResearchRun, run_id)
        if run is None:
            raise NotFound("Research run")

    header_last = request.headers.get("last-event-id")
    cursor = after_id
    if header_last and header_last.isdigit():
        cursor = max(cursor, int(header_last))

    async def event_gen():
        nonlocal cursor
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
                payload = {
                    "id": ev.id,
                    "run_id": ev.run_id,
                    "type": ev.type,
                    "agent": ev.agent,
                    "message": ev.message,
                    "data": ev.data or {},
                    "created_at": ev.created_at.isoformat(),
                }
                yield f"id: {ev.id}\nevent: {ev.type}\ndata: {json.dumps(payload)}\n\n"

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


# --------------------------------------------------------------------------- website source management


@router.get("/sources")
def list_admin_sources(
    _: AdminSession = Depends(require_admin),
    db: Session = Depends(get_db),
    svc: AppServices = Depends(services),
) -> dict[str, Any]:
    now = svc.clock()
    rows = source_registry.ensure_default_sources(db, now)
    db.commit()
    return {
        "sources": [source_registry.source_dict(s, svc.settings, now) for s in rows],
        "adapters": [a.model_dump(mode="json") for a in list_adapters()],
    }


@router.post("/sources", status_code=status.HTTP_201_CREATED)
def create_admin_source(
    body: SourceCreateIn,
    _: AdminSession = Depends(require_admin),
    db: Session = Depends(get_db),
    svc: AppServices = Depends(services),
) -> dict[str, Any]:
    now = svc.clock()
    source_registry.ensure_default_sources(db, now)
    src = source_registry.create_source(
        db,
        key=body.key,
        name=body.name,
        base_url=body.base_url,
        adapter=body.adapter,
        enabled=body.enabled,
        categories=body.categories,
        config=body.config,
        notes=body.notes,
        now=now,
    )
    db.commit()
    return source_registry.source_dict(src, svc.settings, now)


@router.patch("/sources/{source_id}")
def update_admin_source(
    source_id: str,
    body: SourceUpdateIn,
    _: AdminSession = Depends(require_admin),
    db: Session = Depends(get_db),
    svc: AppServices = Depends(services),
) -> dict[str, Any]:
    src = db.get(Source, source_id)
    if src is None:
        raise NotFound("Website source")
    now = svc.clock()
    source_registry.update_source(db, src, body.model_dump(exclude_unset=True), now=now)
    db.commit()
    return source_registry.source_dict(src, svc.settings, now)


@router.delete("/sources/{source_id}")
def delete_admin_source(
    source_id: str,
    _: AdminSession = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, bool]:
    src = db.get(Source, source_id)
    if src is None:
        raise NotFound("Website source")
    source_registry.delete_source(db, src)
    db.commit()
    return {"deleted": True}


@router.post("/sources/{source_id}/test")
async def test_admin_source(
    source_id: str,
    body: SourceTestIn | None = None,
    _: AdminSession = Depends(require_admin),
    db: Session = Depends(get_db),
    svc: AppServices = Depends(services),
) -> dict[str, Any]:
    src = db.get(Source, source_id)
    if src is None:
        raise NotFound("Website source")
    now = svc.clock()
    payload = body or SourceTestIn()
    client = svc.make_http_client(for_admin_test=True)
    report = await discovery_engine.test_source(
        db,
        svc.settings,
        src,
        category=payload.category,
        query=payload.query,
        client=client,
        now=now,
    )
    db.commit()
    return {
        "source": source_registry.source_dict(src, svc.settings, now),
        "report": report,
    }


@router.get("/sources/{source_id}/runs")
def get_admin_source_runs(
    source_id: str,
    _: AdminSession = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    src = db.get(Source, source_id)
    if src is None:
        raise NotFound("Website source")
    rows = db.scalars(
        select(SourceRun)
        .where(SourceRun.source_id == source_id)
        .order_by(SourceRun.started_at.desc())
        .limit(25)
    )
    return [
        {
            "id": r.id,
            "source_id": r.source_id,
            "research_id": r.research_id,
            "run_id": r.run_id,
            "purpose": r.purpose,
            "status": r.status,
            "method": r.method,
            "requests_made": r.requests_made,
            "listings_found": r.listings_found,
            "products_extracted": r.products_extracted,
            "error": r.error,
            "detail": r.detail or {},
            "started_at": r.started_at,
            "finished_at": r.finished_at,
        }
        for r in rows
    ]
