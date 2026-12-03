import json
from collections.abc import Callable, Iterator
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse

from .decisions import add_candidate, apply_choice, complete_research, confirm_brief, select_candidate
from .local_accounts import LocalAccounts
from .needs_analysis import initialize_needs, pending_field, record_reply
from .research_adapters import BriefInterpreter, ResearchCatalog, extract_demo_brief
from .research_models import (
    AttributeEvidence, Brief, Candidate, DecisionRequest, Evidence, ManualCandidateRequest, NeedsAnswer, Research, ResearchRequest,
    ResearchSummary, SelectionRequest,
)
from .research_store import ResearchStore


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def _candidate(research: Research, candidate_id: str) -> Candidate:
    for item in research.candidates:
        if item.id == candidate_id:
            return item
    raise HTTPException(404, "Candidate not found.")


def research_router(
    store: ResearchStore, interpreter: BriefInterpreter, catalog: ResearchCatalog, accounts: LocalAccounts,
) -> APIRouter:
    def no_cache(response: Response) -> None:
        response.headers["Cache-Control"] = "no-store"

    router = APIRouter(prefix="/api/research", tags=["research"], dependencies=[Depends(no_cache)])
    Owner = Annotated[str, Depends(accounts.owner)]

    def load(research_id: str, owner: str) -> tuple[Research, int]:
        result = store.get(research_id, owner)
        if result is None:
            raise HTTPException(404, "Research session not found.")
        return result

    def mutate(research_id: str, owner: str, change: Callable[[Research], None]) -> Research:
        state, revision = load(research_id, owner)
        try:
            change(state)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        if not store.save(state, revision, owner):
            raise HTTPException(409, "Research changed in another request. Reload and retry.")
        return state

    @router.get("")
    def list_sessions(owner: Owner) -> list[ResearchSummary]:
        return store.list(owner)

    @router.post("", status_code=201)
    def create_session(payload: ResearchRequest, request: Request, owner: Owner) -> Research:
        if payload.test:
            account = accounts.current(request)
            if account is None or not account.account.admin:
                raise HTTPException(403, "Administrator access is required for test runs.")
        draft, follow_up = interpreter.draft(payload.request)
        state = Research(request=payload.request, brief=draft, follow_up=follow_up, test=payload.test)
        initialize_needs(state)
        store.create(state, owner)
        request.state.audit_target = state.id
        return state

    @router.get("/{research_id}")
    def get_session(research_id: str, owner: Owner) -> Research:
        return load(research_id, owner)[0]

    @router.post("/{research_id}/needs-reply")
    def answer_needs(research_id: str, payload: NeedsAnswer, owner: Owner) -> Research:
        def change(state: Research) -> None:
            if state.mode != "demo" and payload.answer is not None:
                raise ValueError("Use the connected model to reply to this draft.")
            field = pending_field(state, payload)
            additions = extract_demo_brief(payload.answer or "", budget_reply=field == "budget", screen_reply=field == "screen")
            record_reply(state, payload, field, additions)

        return mutate(research_id, owner, change)

    @router.put("/{research_id}/brief")
    def update_brief(
        research_id: str, brief: Brief, owner: Owner,
        version: Annotated[int | None, Query(ge=0)] = None,
    ) -> Research:
        def change(state: Research) -> None:
            if version is not None and version != state.brief_version:
                raise ValueError("Your requirements changed in another tab. Reload and try again.")
            confirm_brief(state, brief)

        return mutate(research_id, owner, change)

    @router.post("/{research_id}/run")
    def run(research_id: str, request: Request, owner: Owner) -> StreamingResponse:
        state, revision = load(research_id, owner)
        if state.mode != "demo":
            raise HTTPException(409, "Use model research for this session.")
        if not state.confirmed:
            raise HTTPException(409, "Confirm the brief before starting research.")
        if state.researched:
            raise HTTPException(409, "This session already has demo research.")

        def events() -> Iterator[str]:
            request.state.audit_failed = True
            yield _sse("progress", {"message": "Reading the confirmed brief."})
            candidates = catalog.discover(state.brief)
            yield _sse("progress", {"message": f"Loaded {len(candidates)} synthetic candidate records."})
            complete_research(state, candidates)
            if not store.save(state, revision, owner):
                yield _sse("error", {"message": "Research changed in another request. Reload and retry."})
                return
            request.state.audit_failed = False
            yield _sse("complete", state.model_dump(mode="json"))

        return StreamingResponse(
            events(), media_type="text/event-stream", headers={"Cache-Control": "no-store"},
        )

    @router.get("/{research_id}/evidence/{evidence_id}")
    def evidence(research_id: str, evidence_id: str, owner: Owner) -> Evidence | AttributeEvidence:
        state, _ = load(research_id, owner)
        for candidate in state.candidates:
            for item in (*candidate.evidence, *candidate.attributes):
                if item.id == evidence_id:
                    return item
        raise HTTPException(404, "Evidence not found.")

    @router.post("/{research_id}/candidates", status_code=201)
    def create_candidate(research_id: str, payload: ManualCandidateRequest, owner: Owner) -> Research:
        return mutate(research_id, owner, lambda state: add_candidate(state, payload))

    @router.post("/{research_id}/candidates/{candidate_id}/decision")
    def decide(research_id: str, candidate_id: str, decision: DecisionRequest, request: Request, owner: Owner) -> Research:
        request.state.audit_decision = decision.action
        return mutate(research_id, owner, lambda state: apply_choice(state, _candidate(state, candidate_id), decision))

    @router.put("/{research_id}/selection")
    def final_selection(research_id: str, payload: SelectionRequest, owner: Owner) -> Research:
        def change(state: Research) -> None:
            candidate = _candidate(state, payload.candidate_id) if payload.candidate_id is not None else None
            select_candidate(state, candidate)

        return mutate(research_id, owner, change)

    return router
