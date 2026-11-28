"""Technical Specification, Price Research and User Experience agents."""

from __future__ import annotations

import asyncio
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import select

from ..db.models import Candidate, Evidence
from ..domain.enums import CandidateState, EvidenceKind, RequirementKind
from ..llm.base import LLMError, LLMUnavailable
from ..research.sources import classify_url
from ..services import decision_service
from ..services.decision_service import active_requirements, current_basis, timeline
from ..services.evidence_service import spec_resolution
from ..services.read_models import comparison
from .discovery import _rank
from .toolkit import Toolkit


def _candidates(tk: Toolkit) -> list[dict[str, Any]]:
    with tk.ctx() as c:
        out = []
        for cand in c.db.scalars(select(Candidate).where(Candidate.research_id == tk.research_id).order_by(Candidate.created_at)):
            basis = current_basis(timeline(c, cand.id))
            out.append({"id": cand.id, "name": cand.name, "state": cand.state, "url": cand.product_url,
                        "elim_attrs": set(), "elim_reqs": set(basis.requirement_ids if basis and cand.state == CandidateState.ELIMINATED.value else [])})
        reqs = {r.id: r.attribute for r in active_requirements(c, tk.research_id)}
        for o in out:
            o["elim_attrs"] = {reqs[i] for i in o["elim_reqs"] if i in reqs}
        return out


# --------------------------------------------------------------------------- technical specification


class SpecAgent:
    name = "technical_specification"

    async def run(self, tk: Toolkit, focus_ids: list[str] | None = None) -> dict[str, Any]:
        with tk.ctx() as c:
            r = c.research(tk.research_id)
            category = r.category
            needed = [q.attribute for q in active_requirements(c, r.id) if q.attribute != "price_try"]
        todo: list[tuple[str, str, list[str]]] = []
        with tk.ctx() as c:
            for cand in _candidates(tk):
                if focus_ids and cand["id"] not in focus_ids:
                    continue
                if cand["state"] == "eliminated" and not cand["elim_attrs"] & set(needed):
                    continue
                res = spec_resolution(c, cand["id"])
                missing = [a for a in needed if res.get(a, {}).get("status") not in ("verified",)]
                if missing:
                    todo.append((cand["id"], cand["name"], missing))
        tk.emitter.emit("progress", f"{len(todo)} candidate(s) have missing or unverified specifications", self.name, candidates=len(todo))
        for cid, name, missing in todo[:8]:
            urls: list[str] = []
            for q in (f"{name} teknik özellikleri", f"{name} specifications"):
                results = await tk.search(q, self.name)
                urls += [x.url for x in sorted(results, key=lambda x: _rank(x.url))[:3]]
                if len(urls) >= 4:
                    break
            await asyncio.gather(*(tk.process_url(u, category, self.name, only_candidate_id=cid) for u in dict.fromkeys(urls)))
            tk.bump("spec_candidates_researched")
        with tk.ctx() as c:
            r = c.research(tk.research_id)
            matrix = comparison(c, r)
        diffs = _differences(matrix)
        tk.emitter.emit("progress", "Specification comparison updated", self.name, differences=diffs)
        return {"differences": diffs}


def _differences(matrix: dict[str, Any]) -> list[dict[str, Any]]:
    """Attributes where verified values differ between non-eliminated candidates."""
    rows = [c for c in matrix["candidates"] if c["state"] != "eliminated"]
    out = []
    for attr in matrix["attributes"]:
        vals = {c["name"]: c["matrix"].get(attr, {}).get("value") for c in rows if c["matrix"].get(attr, {}).get("status") == "verified"}
        if len({str(v) for v in vals.values()}) > 1:
            out.append({"attribute": attr, "values": vals})
    return out


# --------------------------------------------------------------------------- price research


class PriceAgent:
    name = "price_research"

    async def run(self, tk: Toolkit, only_stale: bool = True, focus_ids: list[str] | None = None) -> dict[str, Any]:
        with tk.ctx() as c:
            category = c.research(tk.research_id).category
        todo = []
        with tk.ctx() as c:
            for cand in _candidates(tk):
                if focus_ids and cand["id"] not in focus_ids:
                    continue
                if cand["state"] == "eliminated" and "price_try" not in cand["elim_attrs"]:
                    continue
                price = spec_resolution(c, cand["id"]).get("price_try")
                if only_stale and price and price["status"] == "verified":
                    continue
                todo.append((cand["id"], cand["name"], cand["url"]))
        tk.emitter.emit("progress", f"{len(todo)} candidate(s) need a current price", self.name, candidates=len(todo))
        for cid, name, url in todo[:10]:
            urls = [url] if url and classify_url(url)[0].value in ("retailer", "manufacturer") else []
            results = await tk.search(f"{name} fiyat satın al", self.name)
            urls += [x.url for x in sorted(results, key=lambda x: _rank(x.url)) if classify_url(x.url)[0].value in ("retailer", "manufacturer", "other")][:3]
            await asyncio.gather(*(tk.process_url(u, category, self.name, only_candidate_id=cid, force=True) for u in dict.fromkeys(urls)))
            tk.bump("price_candidates_researched")
        unresolved = []
        with tk.ctx() as c:
            for cand in _candidates(tk):
                price = spec_resolution(c, cand["id"]).get("price_try")
                if cand["state"] != "eliminated" and (not price or price["status"] != "verified"):
                    unresolved.append(cand["name"])
        if unresolved:
            tk.warn(f"No current, reliable price found for: {', '.join(unresolved[:8])}. They stay pending where the budget matters.", self.name)
        return {"price_unresolved": unresolved}


# --------------------------------------------------------------------------- user experience


class _Summary(BaseModel):
    recurring_pros: list[str] = Field(default_factory=list)
    recurring_cons: list[str] = Field(default_factory=list)
    caveats: list[str] = Field(default_factory=list)


def review_points(tk: Toolkit, candidate_id: str) -> list[dict[str, Any]]:
    with tk.ctx() as c:
        rows = c.db.scalars(select(Evidence).where(Evidence.candidate_id == candidate_id, Evidence.kind == EvidenceKind.REVIEW_POINT.value))
        return [{"id": e.id, "polarity": e.meta.get("polarity"), "statement_type": e.meta.get("statement_type"), "text": e.value, "source_url": e.source_url, "retrieved_at": e.retrieved_at} for e in rows]


class ExperienceAgent:
    name = "user_experience"

    async def run(self, tk: Toolkit, focus_ids: list[str] | None = None) -> dict[str, Any]:
        if tk.llm is None:
            tk.warn("User-experience analysis needs a connected language model to read reviews; it was skipped.", self.name)
            return {"skipped": True}
        with tk.ctx() as c:
            category = c.research(tk.research_id).category
        summaries: dict[str, Any] = {}
        for cand in [x for x in _candidates(tk) if x["state"] != "eliminated" and (not focus_ids or x["id"] in focus_ids)][:6]:
            if len(review_points(tk, cand["id"])) < 3:
                urls: list[str] = []
                for q in (f"{cand['name']} inceleme kullanıcı yorumları", f"{cand['name']} review problems owners"):
                    res = await tk.search(q, self.name)
                    urls += [x.url for x in res if classify_url(x.url)[0].value in ("review", "other")][:3]
                await asyncio.gather(*(tk.process_url(u, category, self.name, only_candidate_id=cand["id"]) for u in dict.fromkeys(urls[:4])))
            pts = review_points(tk, cand["id"])
            if not pts:
                continue
            payload = "\n".join(f"[{p['id']}] ({p['polarity']}, {p['statement_type']}) {p['text']}" for p in pts[:40])
            try:
                s = await tk.llm.complete_json(
                    "Summarize ONLY recurring points (mentioned in at least two entries) from these review excerpts. Keep opinions and technical facts separate: prefix opinion items with 'Opinion:' and measurable facts with 'Fact:'. "
                    "Note disagreement or thin evidence under caveats. Do not add anything not in the list.", payload, _Summary)
                summaries[cand["id"]] = s.model_dump()
            except (LLMError, LLMUnavailable, AttributeError) as exc:
                tk.warn(f"Review summary failed for {cand['name']}: {exc}", self.name)
        tk.emitter.emit("progress", f"Review analysis for {len(summaries)} candidate(s)", self.name, summaries=summaries)
        return {"summaries": summaries}


# --------------------------------------------------------------------------- decision support


class _Tradeoff(BaseModel):
    candidate_id: str
    strengths: list[str] = Field(default_factory=list)
    weaknesses: list[str] = Field(default_factory=list)


class _TradeoffReport(BaseModel):
    summary: str
    candidates: list[_Tradeoff] = Field(default_factory=list)


class DecisionSupportAgent:
    """Explains trade-offs and *proposes* preference-based eliminations. It never changes a
    candidate's state: proposals become ``Suggestion`` rows the user must approve."""

    name = "decision_support"

    async def run(self, tk: Toolkit, candidate_ids: list[str] | None = None, propose: bool = True) -> dict[str, Any]:
        with tk.ctx() as c:
            r = c.research(tk.research_id)
            cmp = comparison(c, r)
            live = [x for x in cmp["candidates"] if x["state"] != "eliminated" and (not candidate_ids or x["id"] in candidate_ids)]
            proposed = 0
            if propose and len(live) > 1:
                best = {x["id"]: (x.get("preference_score") or {"violated": 0, "satisfied": 0}) for x in live}
                for x in live:
                    s = best[x["id"]]
                    others = [best[o["id"]] for o in live if o["id"] != x["id"]]
                    dominated = s["violated"] >= 1 and any(o["violated"] <= s["violated"] and o["satisfied"] > s["satisfied"] for o in others)
                    if not dominated:
                        continue
                    misses = [ch for ch in x.get("checks", []) if ch["kind"] == RequirementKind.PREFERENCE.value and ch["verdict"] == "violated"]
                    rationale = f"{x['name']} misses {s['violated']} verified preference(s): " + "; ".join(f"{m['label']} (observed {', '.join(map(str, m['observed']))})" for m in misses) + ". Another candidate meets more of your preferences. This is a suggestion only; you decide."
                    cand = c.db.get(Candidate, x["id"])
                    if decision_service.add_suggestion(c, r, cand, [m["requirement_id"] for m in misses], rationale, [e for m in misses for e in m["evidence_ids"]]):
                        proposed += 1
            digest = [{"id": x["id"], "name": x["name"], "state": x["state"], "price": x["price"], "preferences": x.get("preference_score"),
                       "checks": [{"label": k["label"], "kind": k["kind"], "verdict": k["verdict"], "observed": k["observed"]} for k in x.get("checks", [])]} for x in live]
        report: dict[str, Any] = {"summary": _fallback_summary(digest), "candidates": [], "mode": "rules"}
        if tk.llm is not None and digest:
            try:
                out = await tk.llm.complete_json(
                    "You help a buyer compare candidates. Use ONLY the structured facts provided. Explain trade-offs between candidates in plain language, "
                    "mention unknown or stale information explicitly, and never recommend overriding a mandatory requirement. candidate_id values must come from the input.",
                    str(digest), _TradeoffReport)
                valid = {d["id"] for d in digest}
                report = {"summary": out.summary, "candidates": [t.model_dump() for t in out.candidates if t.candidate_id in valid], "mode": "llm"}
            except (LLMError, LLMUnavailable) as exc:
                tk.warn(f"Trade-off narrative fell back to rules: {exc}", self.name)
        report["suggestions_created"] = proposed
        tk.emitter.emit("progress", f"Decision support: {proposed} suggestion(s) awaiting your approval", self.name, tradeoffs=report)
        return report


def _fallback_summary(digest: list[dict[str, Any]]) -> str:
    if not digest:
        return "No candidates are currently being evaluated."
    lines = []
    for d in digest:
        p = d.get("preferences") or {}
        price = f"{d['price']['value']:.0f} TL" + (" (stale, needs refresh)" if d["price"]["stale"] else "") if d.get("price") else "price unknown"
        lines.append(f"{d['name']} [{d['state']}]: {price}; preferences met {p.get('satisfied', 0)}/{p.get('total', 0)}, missed {p.get('violated', 0)}, unknown {p.get('unknown', 0)}.")
    return "\n".join(lines)
