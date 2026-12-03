from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, status
from sqlalchemy import func, select

from ..agents.needs_analysis import NeedsAnalysisAgent
from ..db.models import Candidate, Research
from ..domain.extraction import RequirementDraft
from ..llm.base import LLMUnavailable
from ..services import brief_service, conversation_service
from ..services.context import Ctx
from ..services.errors import DomainError
from ..services.monitoring import DbExecutionRecorder
from ..services.read_models import _user_safe_meta, event_dict, restore_snapshot
from ..services.runs import AppServices
from .deps import Identity, get_ctx, identity, research_of, services
from .schemas import (
    BriefOut,
    BriefPatch,
    ChatOut,
    MessageIn,
    MessageOut,
    RequirementIn,
    RequirementPatch,
    SessionCreate,
    SessionOut,
)

router = APIRouter(prefix="/api/v1/sessions", tags=["sessions"])


def _session_out(ctx: Ctx, r: Research) -> SessionOut:
    count = ctx.db.scalar(select(func.count()).select_from(Candidate).where(Candidate.research_id == r.id)) or 0
    return SessionOut(
        id=r.id,
        title=r.title,
        category=r.category,
        brief_confirmed=r.brief_confirmed_revision is not None,
        brief_revision=r.brief_revision,
        candidate_count=count,
        created_at=r.created_at,
        updated_at=r.updated_at,
    )


@router.post("", response_model=SessionOut, status_code=status.HTTP_201_CREATED)
def create_session(
    body: SessionCreate | None = None,
    ident: Identity = Depends(identity),
    ctx: Ctx = Depends(get_ctx),
) -> SessionOut:
    title = (body.title.strip() if body and body.title else "") or "New research"
    r = Research(owner_id=ident.owner_id, title=title, created_at=ctx.now, updated_at=ctx.now)
    ctx.db.add(r)
    ctx.db.flush()
    return _session_out(ctx, r)


@router.get("", response_model=list[SessionOut])
def list_sessions(ident: Identity = Depends(identity), ctx: Ctx = Depends(get_ctx)) -> list[SessionOut]:
    rows = ctx.db.scalars(select(Research).where(Research.owner_id == ident.owner_id).order_by(Research.updated_at.desc()))
    return [_session_out(ctx, r) for r in rows]


@router.get("/{session_id}", response_model=SessionOut)
def get_session(research: Research = Depends(research_of), ctx: Ctx = Depends(get_ctx)) -> SessionOut:
    return _session_out(ctx, research)


@router.get("/{session_id}/restore")
def restore_session(research: Research = Depends(research_of), ctx: Ctx = Depends(get_ctx)) -> dict[str, Any]:
    return restore_snapshot(ctx, research)


@router.get("/{session_id}/messages", response_model=list[MessageOut])
def get_messages(research: Research = Depends(research_of), ctx: Ctx = Depends(get_ctx)) -> list[MessageOut]:
    return [
        MessageOut(id=m.id, role=m.role, content=m.content, meta=_user_safe_meta(m.meta), created_at=m.created_at)
        for m in conversation_service.history(ctx, research.id)
    ]


@router.post("/{session_id}/messages", response_model=ChatOut)
async def post_message(
    body: MessageIn,
    research: Research = Depends(research_of),
    ident: Identity = Depends(identity),
    ctx: Ctx = Depends(get_ctx),
    svc: AppServices = Depends(services),
) -> dict[str, Any]:
    llm = None
    if ident.session.handle is not None and not ident.session.handle.revoked:
        try:
            llm = ident.session.handle.client()
        except LLMUnavailable:
            llm = None
    recorder = DbExecutionRecorder(svc.factory, research.id, run_id=None, clock=svc.clock)
    return await conversation_service.handle_message(ctx, research, body.content, NeedsAnalysisAgent(llm), recorder=recorder)


@router.get("/{session_id}/brief", response_model=BriefOut)
def get_brief(research: Research = Depends(research_of), ctx: Ctx = Depends(get_ctx)) -> dict[str, Any]:
    return brief_service.brief_view(ctx, research)


@router.patch("/{session_id}/brief", response_model=BriefOut)
def patch_brief(
    body: BriefPatch,
    research: Research = Depends(research_of),
    ctx: Ctx = Depends(get_ctx),
) -> dict[str, Any]:
    brief_service.update_brief_meta(ctx, research, body.category, body.usage, body.notes)
    return brief_service.brief_view(ctx, research)


@router.post("/{session_id}/brief/confirm", response_model=BriefOut)
async def confirm_brief(
    auto_research: bool = False,
    research: Research = Depends(research_of),
    ident: Identity = Depends(identity),
    ctx: Ctx = Depends(get_ctx),
    svc: AppServices = Depends(services),
) -> dict[str, Any]:
    view = brief_service.confirm_brief(ctx, research)
    if auto_research and svc.settings.auto_start_research and svc.settings.discovery_enabled and not svc.runs.is_active(research.id):
        ctx.db.commit()
        try:
            run = await svc.runs.start(research.id, "initial_research", ident.session.handle)
            view["research_run_id"] = run.id
        except DomainError:
            pass
    return view


@router.get("/{session_id}/brief/history")
def get_brief_history(research: Research = Depends(research_of), ctx: Ctx = Depends(get_ctx)) -> list[dict[str, Any]]:
    return [
        {
            "id": rev.id,
            "revision": rev.revision,
            "confirmed": rev.confirmed,
            "reason": rev.reason,
            "snapshot": rev.snapshot,
            "created_at": rev.created_at,
        }
        for rev in brief_service.brief_history(ctx, research.id)
    ]


@router.post("/{session_id}/requirements", status_code=status.HTTP_201_CREATED)
def add_requirement(
    body: RequirementIn,
    research: Research = Depends(research_of),
    ctx: Ctx = Depends(get_ctx),
) -> dict[str, Any]:
    draft = RequirementDraft(
        attribute=body.attribute.strip(),
        label=body.label.strip() or body.attribute.strip(),
        kind=body.kind,
        operator=body.operator,
        value=body.value,
        unit=body.unit,
        rationale=body.rationale,
        source="user",
    )
    req, evs = brief_service.add_requirement(ctx, research, draft)
    return {
        "requirement": brief_service._req_dict(req),
        "brief": brief_service.brief_view(ctx, research),
        "events": [event_dict(e) for e in evs],
    }


@router.patch("/{session_id}/requirements/{requirement_id}")
def patch_requirement(
    requirement_id: str,
    body: RequirementPatch,
    research: Research = Depends(research_of),
    ctx: Ctx = Depends(get_ctx),
) -> dict[str, Any]:
    req, evs = brief_service.update_requirement(ctx, research, requirement_id, body.model_dump(exclude_unset=True))
    return {
        "requirement": brief_service._req_dict(req),
        "brief": brief_service.brief_view(ctx, research),
        "events": [event_dict(e) for e in evs],
    }


@router.delete("/{session_id}/requirements/{requirement_id}")
def delete_requirement(
    requirement_id: str,
    research: Research = Depends(research_of),
    ctx: Ctx = Depends(get_ctx),
) -> dict[str, Any]:
    evs = brief_service.remove_requirement(ctx, research, requirement_id)
    return {
        "brief": brief_service.brief_view(ctx, research),
        "events": [event_dict(e) for e in evs],
    }
