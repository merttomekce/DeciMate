from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select

from ..db.models import Candidate, DecisionEvent, Research, Suggestion
from ..rag import RagUnavailable
from ..services import decision_service, evidence_service
from ..services.context import Ctx
from ..services.errors import DomainError, NotFound
from ..services.read_models import (
    candidate_view,
    candidates_view,
    comparison,
    decision_map,
    event_dict,
)
from ..services.runs import AppServices
from .deps import get_ctx, research_of, services
from .schemas import (
    CandidateCreate,
    CandidateOut,
    DecisionEventOut,
    DecisionIn,
    DecisionMapOut,
    DecisionResult,
    EvidenceCreate,
    ReasonIn,
    SuggestionOut,
)

router = APIRouter(prefix="/api/v1/sessions/{session_id}", tags=["candidates"])


def _decision_result(ctx: Ctx, research: Research, cand: Candidate, evs: list[DecisionEvent]) -> dict[str, Any]:
    all_events = decision_service.timeline(ctx, cand.id)
    undone = decision_service.reversed_ids(all_events)
    return {
        "candidate": candidate_view(ctx, research, cand, detailed=True),
        "events": [event_dict(e, undone) for e in evs],
        "blockers": decision_service.blockers_report(ctx, research),
    }


@router.get("/candidates", response_model=list[CandidateOut])
def list_candidates(research: Research = Depends(research_of), ctx: Ctx = Depends(get_ctx)) -> list[dict[str, Any]]:
    return candidates_view(ctx, research, detailed=False)


@router.post("/candidates", response_model=CandidateOut, status_code=status.HTTP_201_CREATED)
def create_candidate(
    body: CandidateCreate,
    research: Research = Depends(research_of),
    ctx: Ctx = Depends(get_ctx),
) -> dict[str, Any]:
    cand = decision_service.add_candidate(
        ctx,
        research,
        body.name,
        brand=body.brand,
        model=body.model,
        product_url=body.product_url,
        discovered_via="manual",
    )
    return candidate_view(ctx, research, cand, detailed=True)


@router.get("/candidates/{candidate_id}", response_model=CandidateOut)
def get_candidate(
    candidate_id: str,
    research: Research = Depends(research_of),
    ctx: Ctx = Depends(get_ctx),
) -> dict[str, Any]:
    cand = ctx.candidate(research.id, candidate_id)
    return candidate_view(ctx, research, cand, detailed=True)


@router.get("/comparison")
def get_comparison(research: Research = Depends(research_of), ctx: Ctx = Depends(get_ctx)) -> dict[str, Any]:
    return comparison(ctx, research)


@router.get("/evidence")
def get_evidence(
    candidate_id: str | None = None,
    key: str | None = None,
    kind: str | None = None,
    research: Research = Depends(research_of),
    ctx: Ctx = Depends(get_ctx),
) -> list[dict[str, Any]]:
    rows = evidence_service.list_evidence(ctx, research.id, candidate_id=candidate_id, key=key, kind=kind)
    return [evidence_service.evidence_dict(ctx, e) for e in rows]


@router.get("/evidence/search")
async def search_evidence(
    q: str = Query(min_length=1, max_length=500),
    candidate_id: str | None = None,
    limit: int = Query(6, ge=1, le=25),
    research: Research = Depends(research_of),
    svc: AppServices = Depends(services),
) -> dict[str, Any]:
    if svc.rag is None:
        raise DomainError("RAG is disabled.", 503, "rag_unavailable")
    try:
        hits = await svc.rag.search(research.id, q, candidate_id=candidate_id, limit=limit)
    except RagUnavailable as exc:
        raise DomainError(str(exc), 503, "rag_unavailable") from None
    return {
        "query": q,
        "hits": [{"score": h.score, "text": h.text, "metadata": h.payload} for h in hits],
    }


@router.post("/candidates/{candidate_id}/evidence", status_code=status.HTTP_201_CREATED)
def add_candidate_evidence(
    candidate_id: str,
    body: EvidenceCreate,
    research: Research = Depends(research_of),
    ctx: Ctx = Depends(get_ctx),
) -> dict[str, Any]:
    cand = ctx.candidate(research.id, candidate_id)
    ev = evidence_service.add_evidence(
        ctx,
        research,
        cand,
        kind=body.kind,
        key=body.key,
        value=body.value,
        source_type=body.source_type,
        source_url=body.source_url,
        unit=body.unit,
        source_name=body.source_name,
        passage=body.passage,
        confidence=body.confidence,
        retrieved_at=body.retrieved_at,
    )
    return {
        "evidence": evidence_service.evidence_dict(ctx, ev),
        "candidate": candidate_view(ctx, research, cand, detailed=True),
    }


@router.post("/candidates/{candidate_id}/decisions", response_model=DecisionResult)
def decide_candidate(
    candidate_id: str,
    body: DecisionIn,
    research: Research = Depends(research_of),
    ctx: Ctx = Depends(get_ctx),
) -> dict[str, Any]:
    cand = ctx.candidate(research.id, candidate_id)
    if body.action == "eliminate":
        evs = decision_service.user_eliminate(ctx, research, cand, body.reason, body.requirement_ids)
    elif body.action == "shortlist":
        evs = decision_service.user_shortlist(ctx, research, cand, body.reason)
    elif body.action == "unshortlist":
        evs = decision_service.user_unshortlist(ctx, research, cand, body.reason)
    else:
        evs = decision_service.user_reopen(ctx, research, cand, body.reason)
    return _decision_result(ctx, research, cand, evs)


@router.post("/candidates/{candidate_id}/reopen", response_model=DecisionResult)
def reopen_candidate(
    candidate_id: str,
    body: ReasonIn | None = None,
    research: Research = Depends(research_of),
    ctx: Ctx = Depends(get_ctx),
) -> dict[str, Any]:
    cand = ctx.candidate(research.id, candidate_id)
    evs = decision_service.user_reopen(ctx, research, cand, body.reason if body else "")
    return _decision_result(ctx, research, cand, evs)


@router.post("/decisions/{event_id}/reverse", response_model=DecisionResult)
def reverse_decision(
    event_id: str,
    body: ReasonIn | None = None,
    research: Research = Depends(research_of),
    ctx: Ctx = Depends(get_ctx),
) -> dict[str, Any]:
    ev = ctx.db.get(DecisionEvent, event_id)
    if ev is None or ev.research_id != research.id:
        raise NotFound("Decision event")
    cand = ctx.candidate(research.id, ev.candidate_id)
    evs = decision_service.reverse(ctx, research, cand, event_id, body.reason if body else "")
    return _decision_result(ctx, research, cand, evs)


@router.get("/decisions", response_model=list[DecisionEventOut])
def list_decisions(
    candidate_id: str | None = None,
    research: Research = Depends(research_of),
    ctx: Ctx = Depends(get_ctx),
) -> list[dict[str, Any]]:
    q = select(DecisionEvent).where(DecisionEvent.research_id == research.id)
    if candidate_id:
        q = q.where(DecisionEvent.candidate_id == candidate_id)
    rows = list(ctx.db.scalars(q.order_by(DecisionEvent.seq)))
    by_cand: dict[str, set[str]] = {}
    for cid in {r.candidate_id for r in rows}:
        by_cand[cid] = decision_service.reversed_ids(decision_service.timeline(ctx, cid))
    return [event_dict(r, by_cand.get(r.candidate_id, set())) for r in rows]


@router.get("/suggestions", response_model=list[SuggestionOut])
def list_suggestions(research: Research = Depends(research_of), ctx: Ctx = Depends(get_ctx)) -> list[SuggestionOut]:
    rows = ctx.db.scalars(select(Suggestion).where(Suggestion.research_id == research.id).order_by(Suggestion.created_at))
    return [
        SuggestionOut(
            id=s.id,
            candidate_id=s.candidate_id,
            requirement_ids=s.requirement_ids,
            evidence_ids=s.evidence_ids,
            rationale=s.rationale,
            status=s.status,
            created_at=s.created_at,
        )
        for s in rows
    ]


@router.post("/suggestions/{suggestion_id}/approve")
def approve_suggestion(
    suggestion_id: str,
    body: ReasonIn | None = None,
    research: Research = Depends(research_of),
    ctx: Ctx = Depends(get_ctx),
) -> dict[str, Any]:
    s, evs = decision_service.resolve_suggestion(ctx, research, suggestion_id, approve=True, reason=body.reason if body else "")
    cand = ctx.candidate(research.id, s.candidate_id)
    return {
        "suggestion": {
            "id": s.id,
            "candidate_id": s.candidate_id,
            "requirement_ids": s.requirement_ids,
            "evidence_ids": s.evidence_ids,
            "rationale": s.rationale,
            "status": s.status,
            "created_at": s.created_at,
        },
        "candidate": candidate_view(ctx, research, cand, detailed=True),
        "events": [event_dict(e) for e in evs],
    }


@router.post("/suggestions/{suggestion_id}/reject")
def reject_suggestion(
    suggestion_id: str,
    body: ReasonIn | None = None,
    research: Research = Depends(research_of),
    ctx: Ctx = Depends(get_ctx),
) -> dict[str, Any]:
    s, _ = decision_service.resolve_suggestion(ctx, research, suggestion_id, approve=False, reason=body.reason if body else "")
    return {
        "suggestion": {
            "id": s.id,
            "candidate_id": s.candidate_id,
            "requirement_ids": s.requirement_ids,
            "evidence_ids": s.evidence_ids,
            "rationale": s.rationale,
            "status": s.status,
            "created_at": s.created_at,
        },
        "events": [],
    }


@router.get("/decision-map", response_model=DecisionMapOut)
def get_decision_map(research: Research = Depends(research_of), ctx: Ctx = Depends(get_ctx)) -> dict[str, Any]:
    return decision_map(ctx, research)
