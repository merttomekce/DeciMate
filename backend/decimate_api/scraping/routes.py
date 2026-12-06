"""User-facing routes for automated product discovery, comparison matrix, and pending verification."""

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, HttpUrl, StringConstraints

from ..compatibility import PRICE_MAX_AGE, resolve_observation
from ..decisions import _record_evaluation
from ..local_accounts import LocalAccounts
from ..model_connection.sessions import COOKIE_NAME as MODEL_COOKIE, ModelSessions
from ..research_models import AttributeEvidence, Evidence, Research, new_id, now
from ..research_store import ResearchStore
from .attributes import attribute_display_label, canonical_attribute_key, category_attributes, normalize_attribute_value
from .engine import DiscoveryCoordinator


class ProvideEvidenceIn(BaseModel):
    field: Literal["price_try", "screen_inches", "attribute"] = "attribute"
    attribute_name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)] | None = None
    value: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=240)]
    source_url: HttpUrl
    source_checked: bool = True


def _build_comparison(research: Research) -> dict[str, Any]:
    # Include user-shortlisted products if any exist; otherwise all viable (active/shortlisted) products
    saved = [c for c in research.candidates if c.on_shortlist and c.status != "eliminated"]
    viable = [c for c in research.candidates if c.status in ("active", "shortlisted")]
    selected = saved or viable

    at = now()
    cat_keys = list(category_attributes(research.brief.category))
    req_keys = [canonical_attribute_key(r.name) or r.name.casefold() for r in research.brief.requirements]
    observed_keys = [
        attr.key or canonical_attribute_key(attr.name) or attr.name.casefold()
        for c in selected
        for attr in c.attributes
        if attr.key != "seller_offer"
    ]
    all_attr_keys = list(dict.fromkeys([*cat_keys, *req_keys, *observed_keys]))
    # Ensure price & screen are always first standard rows if applicable
    spec_keys = [k for k in all_attr_keys if k not in ("screen_inches", "seller_offer")]

    rows: list[dict[str, Any]] = []

    def _cell(display: str, status: str, source_url: str | None = None, source_label: str | None = None) -> dict[str, Any]:
        return {"display": display, "status": status, "source_url": source_url, "source_label": source_label}

    # Price row
    price_cells: dict[str, Any] = {}
    for c in selected:
        obs = resolve_observation(c, "price_try", at=at)
        ev = next((e for e in c.evidence if e.id in obs.evidence_ids), None)
        if obs.value is not None:
            price_cells[c.id] = _cell(f"{obs.value:,.0f} TL", "verified", ev.source_url if ev else None, c.seller or (ev.source_label if ev else None))
        elif obs.issue and "conflicting" in obs.issue.lower():
            price_cells[c.id] = _cell("Conflicting", "conflicting", ev.source_url if ev else None, ev.source_label if ev else None)
        elif obs.issue and "historical" in obs.issue.lower():
            old = next((e for e in c.evidence if e.field == "price_try" and e.value is not None), None)
            price_cells[c.id] = _cell(f"{old.value:,.0f} TL (historical)" if old and old.value else "Historical", "unverified", old.source_url if old else None, old.source_label if old else None)
        else:
            price_cells[c.id] = _cell("Unavailable", "unavailable")
    rows.append({
        "key": "price_try",
        "label": "Price",
        "has_difference": len({v["display"] for v in price_cells.values()}) > 1,
        "cells": price_cells,
    })

    # Seller row
    seller_cells = {
        c.id: _cell(c.seller or "—", "verified" if c.seller else "unavailable", c.product_url, c.seller)
        for c in selected
    }
    rows.append({
        "key": "seller",
        "label": "Seller",
        "has_difference": len({v["display"] for v in seller_cells.values()}) > 1,
        "cells": seller_cells,
    })

    # Screen size row (present for display categories or whenever any candidate has screen evidence)
    if research.brief.category in ("television", "laptop", "smartphone", "monitor") or any(
        any(e.field == "screen_inches" for e in c.evidence) for c in selected
    ):
        scr_cells: dict[str, Any] = {}
        for c in selected:
            obs = resolve_observation(c, "screen_inches", at=at)
            ev = next((e for e in c.evidence if e.id in obs.evidence_ids), None)
            if obs.value is not None:
                scr_cells[c.id] = _cell(f"{obs.value:g} in", "verified", ev.source_url if ev else None, ev.source_label if ev else None)
            elif obs.issue and "conflicting" in obs.issue.lower():
                scr_cells[c.id] = _cell("Conflicting", "conflicting", ev.source_url if ev else None)
            else:
                scr_cells[c.id] = _cell("Unavailable", "unavailable")
        rows.append({
            "key": "screen_inches",
            "label": "Screen size",
            "has_difference": len({v["display"] for v in scr_cells.values()}) > 1,
            "cells": scr_cells,
        })

    # Dynamic category & brief attributes
    for key in spec_keys:
        cells: dict[str, Any] = {}
        any_present = False
        for c in selected:
            matches = [
                a for a in c.attributes
                if (a.key and a.key == key) or canonical_attribute_key(a.name) == key or a.name.casefold() == key
            ]
            if not matches:
                cells[c.id] = _cell("Unavailable", "unavailable")
                continue
            any_present = True
            conflicts = [m for m in matches if m.verification == "conflicting"]
            if conflicts:
                vals = " / ".join(dict.fromkeys(m.value for m in conflicts))
                cells[c.id] = _cell(f"Conflicting ({vals})", "conflicting", conflicts[0].source_url, conflicts[0].source_label)
            else:
                best = next((m for m in matches if m.verification == "verified"), matches[0])
                cells[c.id] = _cell(best.value, best.verification, best.source_url, best.source_label)
        # Keep category rows even when partially unavailable; drop unrequested non-category rows if wholly unavailable
        if any_present or key in category_attributes(research.brief.category) or key in req_keys:
            rows.append({
                "key": key,
                "label": attribute_display_label(key),
                "has_difference": len({v["display"] for v in cells.values() if v["status"] != "unavailable"}) > 1
                or (any(v["status"] != "unavailable" for v in cells.values()) and any(v["status"] == "unavailable" for v in cells.values())),
                "cells": cells,
            })

    return {
        "research_id": research.id,
        "category": research.brief.category,
        "candidates": [
            {
                "id": c.id,
                "name": c.name,
                "brand": c.brand,
                "model_code": c.model_code,
                "image_url": c.image_url,
                "status": c.status,
                "on_shortlist": c.on_shortlist,
                "product_url": c.product_url,
            }
            for c in selected
        ],
        "rows": rows,
        "stale_price_window_hours": int(PRICE_MAX_AGE.total_seconds() // 3600),
    }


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
    def provide_candidate_evidence(
        research_id: str,
        candidate_id: str,
        payload: ProvideEvidenceIn,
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
