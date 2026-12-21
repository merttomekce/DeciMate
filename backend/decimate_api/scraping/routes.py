"""User-facing routes for automated product discovery, comparison matrix, and pending verification."""

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, HttpUrl, StringConstraints

from .comparison import build_comparison as _build_comparison
from ..decisions import _record_evaluation
from ..local_accounts import LocalAccounts
from ..model_connection.sessions import COOKIE_NAME as MODEL_COOKIE, ModelSessions
from ..research_models import AttributeEvidence, Evidence, Research, new_id, now
from ..research_store import ResearchStore
from .attributes import canonical_attribute_key, normalize_attribute_value
from .engine import DiscoveryCoordinator
from .feature_evaluator import evaluate_candidates_with_llm


class ProvideEvidenceIn(BaseModel):
    field: Literal["price_try", "screen_inches", "attribute"] = "attribute"
    attribute_name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)] | None = None
    value: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=240)]
    source_url: HttpUrl
    source_checked: bool = True


def discovery_user_router(
    store: ResearchStore,
    accounts: LocalAccounts,
    coordinator: DiscoveryCoordinator,
    models: ModelSessions | None = None,
) -> APIRouter:
    def no_cache(response: Response) -> None:
        response.headers["Cache-Control"] = "no-store"

    router = APIRouter(prefix="/api/research", tags=["discovery"], dependencies=[Depends(no_cache)])
    Owner = Annotated[str, Depends(accounts.owner)]

    def _model_conn(request: Request):
        if models is None:
            return None
        acc = accounts.current(request)
        sess = models.get(request.cookies.get(MODEL_COOKIE), acc.id if acc else None)
        return sess.connection if sess else None

    @router.post("/{research_id}/discover", status_code=202)
    async def start_discovery(research_id: str, request: Request, owner: Owner) -> dict[str, Any]:
        conn = _model_conn(request)
        try:
            job = await coordinator.start_discovery(research_id, owner, conn)
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from None
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from None
        loaded = store.get(research_id, owner)
        return {"job": job, "research": loaded[0].model_dump(mode="json") if loaded else None}

    @router.get("/{research_id}/discovery")
    async def get_discovery_status(research_id: str, owner: Owner) -> dict[str, Any]:
        loaded = store.get(research_id, owner)
        if loaded is None:
            raise HTTPException(404, "Research session not found.")
        state, _ = loaded
        job = coordinator.scraping_store.latest_job_for_research(research_id)
        safe_job = None if job is None else {
            "id": job["id"],
            "steps": coordinator.scraping_store.activity_steps(job["id"]),
            "status": job["status"],
            "progress_message": job["progress_message"],
            "candidates_created": job["candidates_created"],
            "candidates_updated": job["candidates_updated"],
            "started_at": job["started_at"],
            "finished_at": job["finished_at"],
        }
        return {"job": safe_job, "research": state.model_dump(mode="json")}

    @router.get("/{research_id}/comparison")
    def get_comparison(research_id: str, owner: Owner) -> dict[str, Any]:
        loaded = store.get(research_id, owner)
        if loaded is None:
            raise HTTPException(404, "Research session not found.")
        result = _build_comparison(loaded[0])
        counts = store.document_counts(research_id)
        for candidate in result["candidates"]:
            candidate["review_documents"] = counts.get(candidate["id"], {}).get("review", 0)
        return result

    @router.post("/{research_id}/candidates/{candidate_id}/evidence")
    async def provide_candidate_evidence(
        research_id: str,
        candidate_id: str,
        payload: ProvideEvidenceIn,
        request: Request,
        owner: Owner,
    ) -> Research:
        loaded = store.get(research_id, owner)
        if loaded is None:
            raise HTTPException(404, "Research session not found.")
        state, revision = loaded
        cand = next((c for c in state.candidates if c.id == candidate_id), None)
        if cand is None:
            raise HTTPException(404, "Candidate not found.")

        checked_at = now()
        ver: Literal["verified", "unverified"] = "verified" if payload.source_checked else "unverified"
        url_str = str(payload.source_url)
        if payload.field in ("price_try", "screen_inches"):
            try:
                num = float(payload.value.replace(",", ".").replace("TL", "").replace("inç", "").strip())
            except ValueError:
                raise HTTPException(422, f"Value '{payload.value}' must be numeric for {payload.field}.") from None
            cand.evidence.append(
                Evidence(
                    id=f"{cand.id}-user-{new_id()[:8]}",
                    field=payload.field,
                    value=num,
                    raw_value=payload.value,
                    unit="TL" if payload.field == "price_try" else "in",
                    verification=ver,
                    source_label="User-provided source",
                    source_url=url_str,
                    quote=payload.value,
                    checked_at=checked_at,
                    mode="manual",
                )
            )
        else:
            if not payload.attribute_name:
                raise HTTPException(422, "Provide an attribute_name when submitting attribute evidence.")
            ckey = canonical_attribute_key(payload.attribute_name)
            disp_val, scalar, unit = normalize_attribute_value(ckey or payload.attribute_name, payload.value)
            cand.attributes.append(
                AttributeEvidence(
                    id=f"{cand.id}-user-{new_id()[:8]}",
                    name=payload.attribute_name,
                    value=disp_val or payload.value,
                    verification=ver,
                    source_label="User-provided source",
                    source_url=url_str,
                    quote=f"{payload.attribute_name}: {payload.value}",
                    key=ckey,
                    raw_name=payload.attribute_name,
                    raw_value=payload.value,
                    normalized_value=scalar,
                    unit=unit,
                    checked_at=checked_at,
                )
            )

        if url_str not in cand.source_urls:
            cand.source_urls.append(url_str)
        _record_evaluation(state, cand)
        await evaluate_candidates_with_llm(
            coordinator.gateway,
            _model_conn(request),
            state.brief,
            [cand],
            request_text=state.request,
        )
        if not store.save(state, revision, owner):
            raise HTTPException(409, "Research changed in another request. Reload and retry.")
        return state

    @router.post("/{research_id}/candidates/{candidate_id}/recheck")
    async def recheck_candidate(research_id: str, candidate_id: str, request: Request, owner: Owner) -> Research:
        conn = _model_conn(request)
        try:
            return await coordinator.recheck_candidate(research_id, owner, candidate_id, conn)
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from None
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from None

    return router
