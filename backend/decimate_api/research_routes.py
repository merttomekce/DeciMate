import json
from collections.abc import Callable, Iterator
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import StreamingResponse

from .decisions import add_candidate, apply_choice, complete_research, confirm_brief, select_candidate
from .hifiberry_reviews import SourceUnavailable, fetch_reviews
from .local_accounts import LocalAccounts
from .passage_search import search_passages
from .research_adapters import BriefInterpreter, DocumentCatalog, ResearchCatalog
from .research_models import (
    Brief, Candidate, DecisionRequest, Evidence, ManualCandidateRequest, Research, ResearchRequest,
    ResearchSummary, SelectionRequest, SourcePassage,
)
from .research_store import ResearchStore
from .review_sources import ReviewPage, extract_reviews
from .review_agent import Classifier, ReviewAgentError, ReviewSummary, fixture_themes, summarize


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def _candidate(research: Research, candidate_id: str) -> Candidate:
    for item in research.candidates:
        if item.id == candidate_id:
            return item
    raise HTTPException(404, "Candidate not found.")


def research_router(
    store: ResearchStore, interpreter: BriefInterpreter, catalog: ResearchCatalog, accounts: LocalAccounts,
    semantic_search: Callable[[str, str, list[SourcePassage], str, int], list[SourcePassage]] | None = None,
    review_model: Classifier | None = None,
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
        if not store.save(state, revision, owner=owner):
            raise HTTPException(409, "Research changed in another request. Reload and retry.")
        return state

    @router.get("")
    def list_sessions(owner: Owner) -> list[ResearchSummary]:
        return store.list(owner)

    @router.post("", status_code=201)
    def create_session(payload: ResearchRequest, owner: Owner) -> Research:
        draft, follow_up = interpreter.draft(payload.request)
        state = Research(request=payload.request, brief=draft, follow_up=follow_up)
        store.create(state, owner)
        return state

    @router.get("/{research_id}")
    def get_session(research_id: str, owner: Owner) -> Research:
        return load(research_id, owner)[0]

    @router.put("/{research_id}/brief")
    def update_brief(research_id: str, brief: Brief, owner: Owner) -> Research:
        return mutate(research_id, owner, lambda state: confirm_brief(state, brief))

    @router.post("/{research_id}/run")
    def run(research_id: str, owner: Owner) -> StreamingResponse:
        state, revision = load(research_id, owner)
        if state.mode != "demo":
            raise HTTPException(409, "Use model research for this session.")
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
            if not store.save(state, revision, owner=owner, sources=sources):
                yield _sse("error", {"message": "Research changed in another request. Reload and retry."})
                return
            yield _sse("complete", state.model_dump(mode="json"))

        return StreamingResponse(
            events(), media_type="text/event-stream", headers={"Cache-Control": "no-store"},
        )

    @router.post("/{research_id}/candidates/{candidate_id}/review-sources/hifiberry")
    def fetch_hifiberry_reviews(research_id: str, candidate_id: str, owner: Owner,
                                product_id: int = Query(gt=0, le=2147483647)) -> dict[str, int]:
        state, revision = load(research_id, owner)
        candidate = _candidate(state, candidate_id)
        if not state.confirmed or not candidate.model_code:
            raise HTTPException(409, "Confirm the brief and supply an exact candidate model code.")
        try:
            reviews = fetch_reviews(product_id, candidate.model_code)
        except SourceUnavailable as exc:
            raise HTTPException(502, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if not reviews:
            raise HTTPException(422, "No matching individually verified review citations.")
        if not store.save(state, revision, owner=owner, sources=[(candidate_id, doc) for doc in reviews]):
            raise HTTPException(409, "Research changed during collection. Reload and retry.")
        return {"review_count": len(reviews)}

    @router.post("/{research_id}/candidates/{candidate_id}/review-pages")
    def import_review_page(research_id: str, candidate_id: str, page: ReviewPage, owner: Owner) -> dict[str, int]:
        state, revision = load(research_id, owner)
        candidate = _candidate(state, candidate_id)
        if not state.confirmed or not candidate.model_code:
            raise HTTPException(409, "Confirm the brief and supply an exact candidate model code.")
        try:
            reviews = extract_reviews(page, candidate.model_code)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if not reviews:
            raise HTTPException(422, "No individually citable reviews matched this model.")
        if not store.save(state, revision, owner=owner, sources=[(candidate_id, doc) for doc in reviews]):
            raise HTTPException(409, "Research changed in another request. Reload and retry.")
        return {"review_count": len(reviews)}

    @router.get("/{research_id}/review-summary")
    def review_summary(research_id: str, owner: Owner, model_code: str,
                       method: Literal["fixture", "model"] = "fixture") -> ReviewSummary:
        load(research_id, owner)
        classifier = fixture_themes if method == "fixture" else review_model
        if classifier is None:
            raise HTTPException(503, "Configure a review model to enable model synthesis.")
        try:
            return summarize(model_code, store.list_passages(research_id, model_code), classifier)
        except ReviewAgentError as exc:
            raise HTTPException(502, str(exc)) from exc

    @router.get("/{research_id}/passages")
    def passages(research_id: str, owner: Owner, model_code: str) -> list[SourcePassage]:
        load(research_id, owner)
        return store.list_passages(research_id, model_code)

    @router.get("/{research_id}/passages/search")
    def search(research_id: str, owner: Owner, model_code: str, q: str = Query(min_length=1, max_length=500),
               limit: int = Query(default=5, ge=1, le=20),
               method: Literal["bm25", "semantic"] = "bm25") -> list[SourcePassage]:
        load(research_id, owner)
        records = store.list_passages(research_id, model_code)
        if method == "semantic":
            if semantic_search is None:
                raise HTTPException(503, "Configure DECIMATE_EMBEDDING_DIR to enable semantic retrieval.")
            return semantic_search(research_id, model_code, records, q, limit)
        return search_passages(records, q, limit)

    @router.get("/{research_id}/evidence/{evidence_id}")
    def evidence(research_id: str, evidence_id: str, owner: Owner) -> Evidence:
        load(research_id, owner)
        item = store.get_evidence(research_id, evidence_id)
        if item is not None:
            return item
        raise HTTPException(404, "Evidence not found.")

    @router.post("/{research_id}/candidates", status_code=201)
    def create_candidate(research_id: str, payload: ManualCandidateRequest, owner: Owner) -> Research:
        return mutate(research_id, owner, lambda state: add_candidate(state, payload))

    @router.post("/{research_id}/candidates/{candidate_id}/decision")
    def decide(research_id: str, candidate_id: str, decision: DecisionRequest, owner: Owner) -> Research:
        return mutate(research_id, owner, lambda state: apply_choice(state, _candidate(state, candidate_id), decision))

    @router.put("/{research_id}/selection")
    def final_selection(research_id: str, payload: SelectionRequest, owner: Owner) -> Research:
        def change(state: Research) -> None:
            candidate = _candidate(state, payload.candidate_id) if payload.candidate_id is not None else None
            select_candidate(state, candidate)

        return mutate(research_id, owner, change)

    return router
