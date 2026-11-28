"""LangGraph coordinator.

The coordinator is a deterministic router over specialist agents. It looks at the current
state of the research (candidates, missing evidence, stale prices) and the task, and calls
only the agents that are still needed, so work is never repeated. Agents report errors; the
coordinator records them and carries on with whatever can still be done.

Agents produce evidence and suggestions only. Candidate state changes happen exclusively
through ``decision_service``.
"""

from __future__ import annotations

import logging
import traceback
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy import select

from ..db.models import Candidate
from ..domain.enums import CandidateState, RequirementKind
from ..llm.redact import redact
from ..services import decision_service
from ..services.decision_service import active_requirements
from ..services.evidence_service import spec_resolution
from ..services.read_models import comparison
from .discovery import run_discovery
from .specialists import DecisionSupportAgent, ExperienceAgent, PriceAgent, SpecAgent, review_points
from .toolkit import Toolkit

log = logging.getLogger(__name__)

PIPELINES: dict[str, list[str]] = {
    "initial_research": ["discover", "specs", "prices", "reviews", "evaluate", "investigate", "support"],
    "add_urls": ["discover", "prices", "evaluate", "support"],
    "refresh_prices": ["prices", "evaluate"],
    "investigate": ["investigate", "evaluate"],
    "explain": ["support"],
}


class RunState(TypedDict, total=False):
    task: str
    urls: list[str]
    focus_ids: list[str]
    done: list[str]
    next: str
    errors: list[str]
    outputs: dict[str, Any]
    rounds: int


# --------------------------------------------------------------------------- need checks


def _live(tk: Toolkit) -> list[Candidate]:
    with tk.ctx() as c:
        return [x for x in c.db.scalars(select(Candidate).where(Candidate.research_id == tk.research_id)) if x.state != CandidateState.ELIMINATED.value]


def _needed(tk: Toolkit, step: str, state: RunState) -> bool:
    task = state["task"]
    with tk.ctx() as c:
        research = c.research(tk.research_id)
        reqs = active_requirements(c, research.id)
        cands = [x for x in c.db.scalars(select(Candidate).where(Candidate.research_id == research.id)) if x.state != CandidateState.ELIMINATED.value]
        n_all = len(list(c.db.scalars(select(Candidate.id).where(Candidate.research_id == research.id))))
        if step == "discover":
            return bool(state.get("urls")) or (task == "initial_research" and n_all < tk.settings.target_candidates_min)
        if step == "specs":
            need = [r.attribute for r in reqs if r.attribute != "price_try"]
            return any(spec_resolution(c, x.id).get(a, {}).get("status") != "verified" for x in cands for a in need)
        if step == "prices":
            if task == "refresh_prices":
                return bool(cands)
            return any((spec_resolution(c, x.id).get("price_try") or {}).get("status") != "verified" for x in cands)
        if step == "reviews":
            return tk.llm is not None and any(len(review_points(tk, x.id)) < 3 for x in cands)
        if step == "investigate":
            if state.get("rounds", 0) >= tk.settings.max_investigation_rounds:
                return False
            return any(x.state == CandidateState.PENDING.value for x in cands)
        if step == "support":
            return len(cands) >= 2
    return True  # evaluate


def _decide(tk: Toolkit, state: RunState) -> str:
    done = set(state.get("done", []))
    for step in PIPELINES[state["task"]]:
        if step in done:
            continue
        if _needed(tk, step, state):
            return step
        state.setdefault("done", []).append(step)  # nothing to do: skip, do not repeat research
        tk.emitter.emit("progress", f"Skipping '{step}': nothing new to research", "coordinator", step=step)
        if tk.recorder is not None:
            tk.recorder.skip_step(step, STEP_AGENTS_MAP.get(step, step), "Nothing new to research")
    return "finish"


STEP_AGENTS_MAP: dict[str, str] = {
    "discover": "discovery",
    "specs": "technical_specification",
    "prices": "price_research",
    "reviews": "user_experience",
    "evaluate": "decision_engine",
    "investigate": "coordinator_investigate",
    "support": "decision_support",
}


# --------------------------------------------------------------------------- graph


def build_graph(tk: Toolkit):  # noqa: ANN201
    spec, price, ux, support = SpecAgent(), PriceAgent(), ExperienceAgent(), DecisionSupportAgent()

    async def guarded(step: str, agent: str, state: RunState, fn) -> RunState:  # noqa: ANN001
        tk.emitter.emit("agent_started", f"{agent} started", agent)
        tk.begin_step_trace()
        exec_id: str | None = None
        if tk.recorder is not None:
            exec_id = tk.recorder.start_step(
                step,
                agent,
                {
                    "task": state.get("task"),
                    "urls": state.get("urls", []),
                    "focus_ids": state.get("focus_ids", []),
                    "completed_steps": list(state.get("done", [])),
                },
            )
        out: dict[str, Any] = {}
        try:
            out = await fn() or {}
            tk.emitter.emit("agent_finished", f"{agent} finished", agent)
            if tk.recorder is not None and exec_id is not None:
                tk.recorder.finish_step(
                    exec_id,
                    output_data=out,
                    intermediate_results={"stats": dict(tk.stats), "pages_used": tk.pages_used, "queries_used": tk.queries_used},
                    sources=list(tk.step_sources),
                    validation={
                        "claims_rejected_unverified": tk.step_rejected,
                        "pages_failed": tk.step_failed_pages,
                        "warnings": list(tk.warnings[-5:]),
                    },
                )
        except Exception as exc:  # noqa: BLE001 - the coordinator handles agent failure
            msg = redact(f"{agent} failed: {type(exc).__name__}: {exc}")
            log.error("%s\n%s", msg, redact(traceback.format_exc()))
            state.setdefault("errors", []).append(msg)
            tk.emitter.emit("error", msg, agent)
            if tk.recorder is not None and exec_id is not None:
                tk.recorder.fail_step(
                    exec_id,
                    msg,
                    validation={
                        "claims_rejected_unverified": tk.step_rejected,
                        "pages_failed": tk.step_failed_pages,
                    },
                )
        state.setdefault("done", []).append(step)
        state.setdefault("outputs", {})[step] = out
        return state

    async def coordinator(state: RunState) -> RunState:
        state["next"] = _decide(tk, state)
        tk.emitter.emit("progress", f"Coordinator: next step is '{state['next']}'", "coordinator", step=state["next"])
        return state

    async def n_discover(state: RunState) -> RunState:
        return await guarded("discover", "discovery", state, lambda: run_discovery(tk, state.get("urls", [])))

    async def n_specs(state: RunState) -> RunState:
        return await guarded("specs", spec.name, state, lambda: spec.run(tk, state.get("focus_ids")))

    async def n_prices(state: RunState) -> RunState:
        force = state["task"] == "refresh_prices"
        return await guarded("prices", price.name, state, lambda: price.run(tk, only_stale=not force, focus_ids=state.get("focus_ids")))

    async def n_reviews(state: RunState) -> RunState:
        return await guarded("reviews", ux.name, state, lambda: ux.run(tk, state.get("focus_ids")))

    async def n_evaluate(state: RunState) -> RunState:
        async def go() -> dict[str, Any]:
            with tk.ctx() as c:
                r = c.research(tk.research_id)
                events = decision_service.reevaluate(c, r)
                counts: dict[str, int] = {}
                for x in c.db.scalars(select(Candidate).where(Candidate.research_id == r.id)):
                    counts[x.state] = counts.get(x.state, 0) + 1
                blockers = decision_service.blockers_report(c, r)
            tk.emitter.emit("progress", f"Deterministic evaluation applied: {counts}", "decision_engine", counts=counts, events=len(events))
            if blockers["exhausted"]:
                tk.emitter.emit("warning", blockers["message"], "decision_engine", blockers=blockers["blockers"])
            return {"counts": counts, "blockers": blockers}

        return await guarded("evaluate", "decision_engine", state, go)

    async def n_investigate(state: RunState) -> RunState:
        async def go() -> dict[str, Any]:
            pending = [x.id for x in _live(tk) if x.state == CandidateState.PENDING.value]
            tk.emitter.emit("progress", f"Bounded investigation for {len(pending)} pending candidate(s) (round {state.get('rounds', 0) + 1} of {tk.settings.max_investigation_rounds})", "coordinator")
            await spec.run(tk, pending)
            await price.run(tk, only_stale=True, focus_ids=pending)
            state["rounds"] = state.get("rounds", 0) + 1
            still = [x.name for x in _live(tk) if x.state == CandidateState.PENDING.value]
            if still:
                tk.warn(f"Still unresolved after investigation (kept Pending, not decided): {', '.join(still[:8])}", "coordinator")
            return {"still_pending": still}

        return await guarded("investigate", "coordinator", state, go)

    async def n_support(state: RunState) -> RunState:
        return await guarded("support", support.name, state, lambda: support.run(tk, state.get("focus_ids"), propose=True))

    g = StateGraph(RunState)
    g.add_node("coordinator", coordinator)
    for name, fn in [("discover", n_discover), ("specs", n_specs), ("prices", n_prices), ("reviews", n_reviews), ("evaluate", n_evaluate), ("investigate", n_investigate), ("support", n_support)]:
        g.add_node(name, fn)
        g.add_edge(name, "coordinator")
    g.add_edge(START, "coordinator")
    g.add_conditional_edges("coordinator", lambda s: s["next"], {k: k for k in ["discover", "specs", "prices", "reviews", "evaluate", "investigate", "support"]} | {"finish": END})
    return g.compile()


async def run_pipeline(tk: Toolkit, task: str, urls: list[str] | None = None, focus_ids: list[str] | None = None) -> dict[str, Any]:
    if task not in PIPELINES:
        raise ValueError(f"unknown task {task}")
    graph = build_graph(tk)
    final = await graph.ainvoke({"task": task, "urls": urls or [], "focus_ids": focus_ids or [], "done": [], "errors": [], "outputs": {}, "rounds": 0}, {"recursion_limit": 60})
    return {"errors": final.get("errors", []), "outputs": final.get("outputs", {}), "done": final.get("done", [])}
