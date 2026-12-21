import json
from collections.abc import Callable, Iterator
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse

from .agents.decision_support import describe_saved_options
from .agents.workflow import build_research_graph
from .chat_controls import apply_control, source_choice
from .decisions import add_candidate, apply_choice, complete_research, confirm_brief, select_candidate
from .local_accounts import LocalAccounts
from .listings import refresh_offers
from .evidence_retrieval import EvidenceRetriever
from .needs_analysis import asks_for_advice, initialize_needs, pending_field, record_advice, record_reply
from .research_adapters import BriefInterpreter, DocumentCatalog, ResearchCatalog, extract_demo_brief
from .research_models import (
    AttributeEvidence, Brief, Candidate, DecisionRequest, Evidence, ManualCandidateRequest, NeedsAnswer, Research, ResearchRequest,
    ResearchSummary, SelectionRequest, SourcePassage,
)
from .research_store import ResearchStore
from .review_agent import Classifier, ReviewAgentError, ReviewSummary, fixture_themes, summarize
from .review_sources import ReviewPage, extract_reviews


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
    on_delete: Callable[[str], None] | None = None,
) -> APIRouter:
    graph = build_research_graph()
    retriever = EvidenceRetriever(store, semantic_search)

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

    @router.get("/{research_id}/passages")
    def passages(research_id: str, owner: Owner, model_code: str) -> list[SourcePassage]:
        records = store.list_passages(research_id, owner, model_code)
        if records is None:
            raise HTTPException(404, "Research session not found.")
        return records

    @router.post("/{research_id}/candidates/{candidate_id}/review-pages")
    def import_review_page(research_id: str, candidate_id: str, page: ReviewPage, owner: Owner) -> dict[str, int]:
        state, revision = load(research_id, owner)
        candidate = _candidate(state, candidate_id)
        if not state.confirmed or not candidate.model_code:
            raise HTTPException(409, "Confirm the brief and supply an exact candidate model code.")
        try:
            reviews = extract_reviews(page, candidate.model_code, candidate.variants)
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
        records = passages(research_id, owner, model_code)
        classifier = fixture_themes if method == "fixture" else review_model
        if classifier is None:
            raise HTTPException(503, "Configure a review model to enable model synthesis.")
        try:
            return summarize(model_code, records, classifier)
        except ReviewAgentError as exc:
            raise HTTPException(502, str(exc)) from exc

    @router.get("/{research_id}/passages/search")
    def search(research_id: str, owner: Owner, model_code: str, q: str = Query(min_length=1, max_length=500),
               limit: int = Query(default=5, ge=1, le=20),
               method: Literal["bm25", "semantic"] = "bm25",
               kind: Literal["review", "rating", "offer", "specification"] | None = None) -> list[SourcePassage]:
        if method == "semantic":
            if semantic_search is None:
                raise HTTPException(503, "Configure DECIMATE_EMBEDDING_DIR to enable semantic retrieval.")
        hits = retriever.search(research_id, owner, model_code, q, limit, kinds={kind} if kind else None,
                                method=method)
        if hits is None:
            raise HTTPException(404, "Research session not found.")
        return hits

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
        state.result_source = source_choice(payload.request) or "all"
        initialize_needs(state)
        store.create(state, owner)
        request.state.audit_target = state.id
        return state

    @router.get("/{research_id}")
    def get_session(research_id: str, owner: Owner) -> Research:
        return load(research_id, owner)[0]

    @router.delete("/{research_id}", status_code=204)
    def delete_session(research_id: str, request: Request, owner: Owner) -> Response:
        if not store.delete(research_id, owner):
            raise HTTPException(404, "Research session not found.")
        if on_delete is not None:
            on_delete(research_id)
        request.state.audit_target = research_id
        return Response(status_code=204)

    @router.post("/{research_id}/needs-reply")
    def answer_needs(research_id: str, payload: NeedsAnswer, owner: Owner) -> Research:
        def change(state: Research) -> None:
            if state.mode != "demo" and payload.answer is not None:
                raise ValueError("Use the connected model to reply to this draft.")
            field = pending_field(state, payload)
            if payload.answer and apply_control(store.engine, state, owner, payload.answer):
                return
            if payload.answer and asks_for_advice(payload.answer):
                report = graph.invoke({"research": state})["report"]
                record_advice(state, payload.answer, describe_saved_options(report.advice, state.candidates))
                return
            additions = extract_demo_brief(
                payload.answer or "", budget_reply=field == "budget",
                screen_reply=field == "screen", category_reply=field == "category",
            )
            record_reply(state, payload, field, additions)

        return mutate(research_id, owner, change)

    @router.put("/{research_id}/result-source/{source}")
    def choose_source(research_id: str, source: Literal["all", "used", "other"], owner: Owner) -> Research:
        def change(state: Research) -> None:
            if not state.confirmed:
                raise ValueError("Confirm your requirements before viewing offers.")
            state.result_source = source
            if source != "other":
                refresh_offers(store.engine, state, owner)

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
            sources = catalog.documents(candidates) if isinstance(catalog, DocumentCatalog) else []
            if not store.save(state, revision, owner, sources=sources):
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
