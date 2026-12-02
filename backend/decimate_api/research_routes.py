import json
from collections.abc import Callable, Iterator
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse

from .decisions import add_candidate, apply_choice, complete_research, confirm_brief, select_candidate
from .passage_search import search_passages
from .research_adapters import BriefInterpreter, DocumentCatalog, ResearchCatalog
from .research_models import (
    Brief, Candidate, DecisionRequest, Evidence, ManualCandidateRequest, Research, ResearchRequest,
    ResearchSummary, SelectionRequest, SourcePassage,
)
from .research_store import ResearchStore
from .review_agent import Classifier, ReviewAgentError, ReviewSummary, fixture_themes, summarize


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def _candidate(research: Research, candidate_id: str) -> Candidate:
    for item in research.candidates:
        if item.id == candidate_id:
            return item
    raise HTTPException(404, "Candidate not found.")


def research_router(
    store: ResearchStore, interpreter: BriefInterpreter, catalog: ResearchCatalog,
    semantic_search: Callable[[str, str, list[SourcePassage], str, int], list[SourcePassage]] | None = None,
    review_model: Classifier | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api/research", tags=["research"])

    def load(research_id: str) -> tuple[Research, int]:
        result = store.get(research_id)
        if result is None:
            raise HTTPException(404, "Research session not found.")
        return result

    def mutate(research_id: str, change: Callable[[Research], None]) -> Research:
        state, revision = load(research_id)
        try:
            change(state)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        if not store.save(state, revision):
            raise HTTPException(409, "Research changed in another request. Reload and retry.")
        return state

    @router.get("")
    def list_sessions() -> list[ResearchSummary]:
        return store.list()

    @router.post("", status_code=201)
    def create_session(payload: ResearchRequest) -> Research:
        draft, follow_up = interpreter.draft(payload.request)
        state = Research(request=payload.request, brief=draft, follow_up=follow_up)
        store.create(state)
        return state

    @router.get("/{research_id}")
    def get_session(research_id: str) -> Research:
        return load(research_id)[0]

    @router.put("/{research_id}/brief")
    def update_brief(research_id: str, brief: Brief) -> Research:
        return mutate(research_id, lambda state: confirm_brief(state, brief))

    @router.post("/{research_id}/run")
    def run(research_id: str) -> StreamingResponse:
        state, revision = load(research_id)
        if not state.confirmed:
            raise HTTPException(409, "Confirm the brief before starting research.")
        if state.researched:
            raise HTTPException(409, "This session already has demo research.")

        def events() -> Iterator[str]:
            yield _sse("progress", {"message": "Reading the confirmed brief."})
            candidates = catalog.discover(state.brief)
            yield _sse("progress", {"message": f"Loaded {len(candidates)} synthetic candidate records."})
            complete_research(state, candidates)
            sources = catalog.documents(candidates) if isinstance(catalog, DocumentCatalog) else []
            if not store.save(state, revision, sources):
                yield _sse("error", {"message": "Research changed in another request. Reload and retry."})
                return
            yield _sse("complete", state.model_dump(mode="json"))

        return StreamingResponse(
            events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"},
        )

    @router.get("/{research_id}/review-summary")
    def review_summary(research_id: str, model_code: str,
                       method: Literal["fixture", "model"] = "fixture") -> ReviewSummary:
        load(research_id)
        classifier = fixture_themes if method == "fixture" else review_model
        if classifier is None:
            raise HTTPException(503, "Configure a review model to enable model synthesis.")
        try:
            return summarize(model_code, store.list_passages(research_id, model_code), classifier)
        except ReviewAgentError as exc:
            raise HTTPException(502, str(exc)) from exc

    @router.get("/{research_id}/passages")
    def passages(research_id: str, model_code: str) -> list[SourcePassage]:
        load(research_id)
        return store.list_passages(research_id, model_code)

    @router.get("/{research_id}/passages/search")
    def search(research_id: str, model_code: str, q: str = Query(min_length=1, max_length=500),
               limit: int = Query(default=5, ge=1, le=20),
               method: Literal["bm25", "semantic"] = "bm25") -> list[SourcePassage]:
        load(research_id)
        records = store.list_passages(research_id, model_code)
        if method == "semantic":
            if semantic_search is None:
                raise HTTPException(503, "Configure DECIMATE_EMBEDDING_DIR to enable semantic retrieval.")
            return semantic_search(research_id, model_code, records, q, limit)
        return search_passages(records, q, limit)

    @router.get("/{research_id}/evidence/{evidence_id}")
    def evidence(research_id: str, evidence_id: str) -> Evidence:
        item = store.get_evidence(research_id, evidence_id)
        if item is not None:
            return item
        load(research_id)
        raise HTTPException(404, "Evidence not found.")

    @router.post("/{research_id}/candidates", status_code=201)
    def create_candidate(research_id: str, payload: ManualCandidateRequest) -> Research:
        return mutate(research_id, lambda state: add_candidate(state, payload))

    @router.post("/{research_id}/candidates/{candidate_id}/decision")
    def decide(research_id: str, candidate_id: str, decision: DecisionRequest) -> Research:
        return mutate(research_id, lambda state: apply_choice(state, _candidate(state, candidate_id), decision))

    @router.put("/{research_id}/selection")
    def final_selection(research_id: str, payload: SelectionRequest) -> Research:
        def change(state: Research) -> None:
            candidate = _candidate(state, payload.candidate_id) if payload.candidate_id is not None else None
            select_candidate(state, candidate)

        return mutate(research_id, change)

    return router
