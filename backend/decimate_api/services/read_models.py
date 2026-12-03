"""Read models: candidate views, comparison, decision map, restore snapshot.

The decision map is a *UI-independent graph* (nodes, edges, typed relations). React Flow is
just one renderer for it: the frontend maps these nodes and edges, it adds no logic.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

from sqlalchemy import select

from ..db.models import Candidate, DecisionEvent, Evidence, Message, Research, ResearchRun, Suggestion
from ..domain.engine import Evaluation, preference_score
from ..domain.enums import CandidateState, RequirementKind, SuggestionStatus, Verdict
from .brief_service import _req_dict, brief_view
from .context import Ctx
from .decision_service import active_requirements, blockers_report, current_basis, evaluate_candidate, latest_effective, reversed_ids, timeline
from .evidence_service import evidence_dict, list_evidence, spec_resolution


def event_dict(e: DecisionEvent, undone: set[str] | None = None) -> dict[str, Any]:
    return {
        "id": e.id, "seq": e.seq, "candidate_id": e.candidate_id, "kind": e.kind, "actor": e.actor, "from_state": e.from_state, "to_state": e.to_state, "reason": e.reason,
        "requirement_ids": e.requirement_ids, "evidence_ids": e.evidence_ids, "brief_revision": e.brief_revision, "reverses_event_id": e.reverses_event_id,
        "suggestion_id": e.suggestion_id, "reversed": (e.id in undone) if undone is not None else False, "created_at": e.created_at,
    }


def _pending_details(ctx: Ctx, research: Research, c: Candidate, ev: Evaluation) -> dict[str, Any] | None:
    if c.state != CandidateState.PENDING.value:
        return None
    all_evidence = {e.id: evidence_dict(ctx, e) for e in list_evidence(ctx, research.id, candidate_id=c.id)}
    unresolved: list[dict[str, Any]] = []
    for ch in ev.checks:
        if ch.kind != RequirementKind.HARD or ch.verdict not in (Verdict.UNKNOWN, Verdict.CONFLICTING, Verdict.STALE):
            continue
        ev_ids = list(dict.fromkeys(ch.evidence_ids + ch.unverified_evidence_ids))
        related_ev = [all_evidence[eid] for eid in ev_ids if eid in all_evidence]
        if ch.verdict == Verdict.STALE:
            action = "Refresh price offers or provide a current price."
        elif ch.verdict == Verdict.CONFLICTING:
            action = "Request targeted verification or provide an authoritative manufacturer/retailer URL."
        else:
            action = "Request additional research or supply the missing specification/source."
        unresolved.append(
            {
                "requirement_id": ch.requirement_id,
                "attribute": ch.attribute,
                "label": ch.label,
                "issue_type": ch.verdict.value,
                "detail": ch.detail,
                "observed_values": ch.observed,
                "evidence": related_ev,
                "can_resolve_via_research": True,
                "recommended_action": action,
            }
        )
    if not unresolved:
        return {
            "summary": "Additional verification is needed before this candidate can be shortlisted or eliminated.",
            "can_resolve_via_research": True,
            "unresolved_requirements": [],
        }
    summary = "; ".join(f"{u['label']} ({u['issue_type']})" for u in unresolved)
    return {
        "summary": f"Waiting on verification for: {summary}.",
        "can_resolve_via_research": any(u["can_resolve_via_research"] for u in unresolved),
        "unresolved_requirements": unresolved,
    }


def _offers_and_links(ctx: Ctx, research_id: str, c: Candidate) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    rows = list_evidence(ctx, research_id, candidate_id=c.id)
    offers: list[dict[str, Any]] = []
    seen_offer: set[tuple[str, str]] = set()
    freshness_hours = ctx.settings.price_freshness_hours

    for e in rows:
        if e.kind == "offer" and isinstance(e.value, (int, float)):
            meta = e.meta or {}
            seller = str(meta.get("seller") or e.source_name or "Retailer")
            url = str(meta.get("offer_url") or e.source_url or "") or None
            sig = (seller.casefold(), url or "")
            if sig in seen_offer:
                continue
            seen_offer.add(sig)
            stale = (ctx.now - e.retrieved_at).total_seconds() / 3600 > freshness_hours
            offers.append(
                {
                    "price": float(e.value),
                    "currency": e.unit or "TRY",
                    "seller": seller,
                    "url": url,
                    "source_name": e.source_name,
                    "retrieved_at": e.retrieved_at,
                    "stale": stale,
                }
            )
    offers.sort(key=lambda o: (bool(o["stale"]), o["price"]))

    links: list[dict[str, str]] = []
    seen_urls: set[str] = set()

    def _add_link(url: str | None, label: str | None = None) -> None:
        if not url or not url.startswith(("http://", "https://")) or url in seen_urls:
            return
        seen_urls.add(url)
        host = (urlparse(url).hostname or "").replace("www.", "")
        lbl = (label or host or "Source").strip()
        links.append({"label": lbl, "url": url})

    _add_link(c.product_url)
    for o in offers:
        _add_link(o.get("url"), o.get("seller"))
    for e in rows:
        _add_link(e.source_url, e.source_name)
    return offers[:10], links[:8]


def candidate_view(ctx: Ctx, research: Research, c: Candidate, detailed: bool = True) -> dict[str, Any]:
    events = timeline(ctx, c.id)
    undone = reversed_ids(events)
    last = latest_effective(events)
    basis = current_basis(events)
    offers, source_links = _offers_and_links(ctx, research.id, c)
    out: dict[str, Any] = {
        "id": c.id, "name": c.name, "brand": c.brand, "model": c.model, "state": c.state,
        "product_url": c.product_url, "image_url": c.image_url, "discovered_via": c.discovered_via,
        "state_reason": basis.reason if basis else "", "last_event_id": last.id if last else None, "reversible_event_id": last.id if last and last.kind not in ("candidate_added",) else None,
        "pending_details": None,
        "offers": offers,
        "sources": source_links,
    }
    if research.brief_confirmed_revision is not None:
        ev = evaluate_candidate(ctx, research, c)
        out["engine_proposal"] = ev.proposed_state.value
        out["preference_score"] = preference_score(ev)
        out["checks"] = [ch.model_dump(mode="json") for ch in ev.checks]
        out["pending_details"] = _pending_details(ctx, research, c, ev)
    specs = spec_resolution(ctx, c.id)
    out["specs"] = specs
    price = specs.get("price_try")
    best_offer = next((o for o in offers if price and abs(o["price"] - float(price["value"])) < 0.01), offers[0] if offers else None) if price and price["value"] is not None else None
    out["price"] = None if not price or price["value"] is None else {
        "value": price["value"], "currency": "TRY", "status": price["status"], "checked_at": price.get("checked_at"), "stale": price["status"] == "stale",
        "seller": best_offer.get("seller") if best_offer else None,
        "offer_url": best_offer.get("url") if best_offer else None,
        "note": "Last known price; refresh before relying on it." if price["status"] == "stale" else "Checked within the freshness window.",
    }
    sug = ctx.db.scalar(select(Suggestion).where(Suggestion.candidate_id == c.id, Suggestion.status == SuggestionStatus.PROPOSED.value))
    out["pending_suggestion_id"] = sug.id if sug else None
    if detailed:
        out["history"] = [event_dict(e, undone) for e in events]
    return out


def candidates_view(ctx: Ctx, research: Research, detailed: bool = False) -> list[dict[str, Any]]:
    rows = ctx.db.scalars(select(Candidate).where(Candidate.research_id == research.id).order_by(Candidate.created_at))
    return [candidate_view(ctx, research, c, detailed) for c in rows]


def comparison(ctx: Ctx, research: Research) -> dict[str, Any]:
    reqs = active_requirements(ctx, research.id)
    cands = list(ctx.db.scalars(select(Candidate).where(Candidate.research_id == research.id).order_by(Candidate.created_at)))
    keys = sorted({r.attribute for r in reqs})
    rows = []
    for c in cands:
        specs = spec_resolution(ctx, c.id)
        keys_all = list(dict.fromkeys(keys + sorted(specs)))
        row = candidate_view(ctx, research, c, detailed=False)
        row["matrix"] = {k: specs.get(k, {"status": "unknown", "value": None, "values": [], "evidence_ids": []}) for k in keys_all}
        rows.append(row)
    all_keys = list(dict.fromkeys(keys + sorted({k for r in rows for k in r["matrix"]})))
    return {"requirements": [_req_dict(r) for r in reqs], "attributes": all_keys, "candidates": rows, "blockers": blockers_report(ctx, research)}


# --------------------------------------------------------------------------- decision map


def decision_map(ctx: Ctx, research: Research) -> dict[str, Any]:
    nodes: list[dict[str, Any]] = [{"id": "brief", "type": "brief", "label": research.category or "Brief", "state": "confirmed" if research.brief_confirmed_revision is not None else "draft",
                                    "data": {"revision": research.brief_revision, "usage": research.usage or []}}]
    edges: list[dict[str, Any]] = []
    reqs = active_requirements(ctx, research.id)
    req_ids = {r.id for r in reqs}
    for r in reqs:
        d = _req_dict(r)
        nodes.append({"id": f"req:{r.id}", "type": "requirement", "label": d["description"], "state": r.kind, "data": d})
        edges.append({"id": f"brief>req:{r.id}", "source": "brief", "target": f"req:{r.id}", "relation": "defines"})
    evidence_needed: set[str] = set()
    for c in ctx.db.scalars(select(Candidate).where(Candidate.research_id == research.id).order_by(Candidate.created_at)):
        cv = candidate_view(ctx, research, c, detailed=False)
        nodes.append({"id": f"cand:{c.id}", "type": "candidate", "label": c.name, "state": c.state,
                      "data": {"candidate_id": c.id, "state_reason": cv["state_reason"], "price": cv["price"], "preference_score": cv.get("preference_score"), "pending_suggestion_id": cv["pending_suggestion_id"],
                               "reversible_event_id": cv["reversible_event_id"]}})
        edges.append({"id": f"brief>cand:{c.id}", "source": "brief", "target": f"cand:{c.id}", "relation": "considers"})
        events = timeline(ctx, c.id)
        undone = reversed_ids(events)
        for e in events:
            nid = f"dec:{e.id}"
            nodes.append({"id": nid, "type": "decision", "label": e.kind.replace("_", " "), "state": e.to_state, "data": event_dict(e, undone)})
            edges.append({"id": f"cand:{c.id}>{nid}", "source": f"cand:{c.id}", "target": nid, "relation": "decided"})
            for rid in e.requirement_ids:
                if rid in req_ids:
                    edges.append({"id": f"{nid}>req:{rid}", "source": nid, "target": f"req:{rid}", "relation": "based_on"})
            for evid in e.evidence_ids:
                evidence_needed.add(evid)
                edges.append({"id": f"{nid}>ev:{evid}", "source": nid, "target": f"ev:{evid}", "relation": "supported_by"})
            if e.reverses_event_id:
                edges.append({"id": f"{nid}>dec:{e.reverses_event_id}", "source": nid, "target": f"dec:{e.reverses_event_id}", "relation": "reverses"})
    for ev in list_evidence(ctx, research.id):
        if ev.id in evidence_needed:
            d = evidence_dict(ctx, ev)
            nodes.append({"id": f"ev:{ev.id}", "type": "evidence", "label": f"{ev.key} = {ev.value}", "state": d["freshness"], "data": d})
    return {"version": 1, "research_id": research.id, "brief_revision": research.brief_revision, "generated_at": ctx.now, "nodes": nodes, "edges": edges}


def map_consistency_errors(ctx: Ctx, research: Research) -> list[str]:
    """Invariants between the persisted state and the map representation. Empty list = consistent."""
    m = decision_map(ctx, research)
    node_state = {n["id"]: n["state"] for n in m["nodes"] if n["type"] == "candidate"}
    errs: list[str] = []
    for c in ctx.db.scalars(select(Candidate).where(Candidate.research_id == research.id)):
        if node_state.get(f"cand:{c.id}") != c.state:
            errs.append(f"candidate {c.id} state {c.state} != map {node_state.get(f'cand:{c.id}')}")
        events = timeline(ctx, c.id)
        last = latest_effective(events)
        if last is None or last.to_state != c.state:
            errs.append(f"candidate {c.id}: latest effective event does not explain state {c.state}")
        if c.state == "eliminated" and not (last and last.reason):
            errs.append(f"candidate {c.id}: eliminated without recorded reason")
    ids = {n["id"] for n in m["nodes"]}
    errs += [f"dangling edge {e['id']}" for e in m["edges"] if e["source"] not in ids or e["target"] not in ids]
    return errs


# --------------------------------------------------------------------------- restore


def _user_safe_meta(meta: dict[str, Any] | None) -> dict[str, Any]:
    if not meta:
        return {}
    out: dict[str, Any] = {}
    if "questions" in meta:
        out["questions"] = meta["questions"]
    if "ready_to_confirm" in meta:
        out["ready_to_confirm"] = bool(meta["ready_to_confirm"])
    return out


def restore_snapshot(ctx: Ctx, research: Research) -> dict[str, Any]:
    cands = candidates_view(ctx, research, detailed=True)
    events = [event_dict(e, reversed_ids([x for x in timeline(ctx, e.candidate_id)])) for e in ctx.db.scalars(select(DecisionEvent).where(DecisionEvent.research_id == research.id).order_by(DecisionEvent.seq))]
    sugg = [{"id": s.id, "candidate_id": s.candidate_id, "requirement_ids": s.requirement_ids, "evidence_ids": s.evidence_ids, "rationale": s.rationale, "status": s.status, "created_at": s.created_at}
            for s in ctx.db.scalars(select(Suggestion).where(Suggestion.research_id == research.id).order_by(Suggestion.created_at))]
    run = ctx.db.scalar(select(ResearchRun).where(ResearchRun.research_id == research.id).order_by(ResearchRun.started_at.desc()))
    msgs = [{"id": m.id, "role": m.role, "content": m.content, "meta": _user_safe_meta(m.meta), "created_at": m.created_at} for m in ctx.db.scalars(select(Message).where(Message.research_id == research.id).order_by(Message.created_at, Message.id))]
    stale = [c["id"] for c in cands if (c.get("price") or {}).get("stale")]
    shortlist = [c for c in cands if c["state"] == CandidateState.SHORTLISTED.value] + [c for c in cands if c["state"] == CandidateState.ACTIVE.value]
    pending = [c for c in cands if c["state"] == CandidateState.PENDING.value]
    eliminated = [c for c in cands if c["state"] == CandidateState.ELIMINATED.value]
    return {
        "research": {"id": research.id, "title": research.title, "category": research.category, "created_at": research.created_at, "updated_at": research.updated_at},
        "brief": brief_view(ctx, research), "candidates": cands,
        "results_grouped": {"shortlist": shortlist, "pending": pending, "eliminated": eliminated},
        "decision_history": events, "suggestions": sugg, "decision_map": decision_map(ctx, research),
        "evidence": [evidence_dict(ctx, e) for e in list_evidence(ctx, research.id)], "messages": msgs, "blockers": blockers_report(ctx, research),
        "latest_run": None if run is None else {"id": run.id, "task": run.task, "status": run.status, "started_at": run.started_at, "finished_at": run.finished_at},
        "needs_price_refresh": stale,
        "notice": "Prices marked stale are historical. They are not current and must be refreshed before use." if stale else "",
    }
