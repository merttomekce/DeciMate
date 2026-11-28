"""Conversational needs analysis: message in -> brief updates + follow-up questions out."""

from __future__ import annotations

import logging
import time
from typing import Any

from sqlalchemy import select

from ..agents.needs_analysis import NeedsAnalysisAgent
from ..db.models import Candidate, Message, Research
from ..domain.categories import CRITICAL_IMPORTANCE, GENERIC, Slot, is_ready_for_research, missing_slots, profile_for
from ..domain.enums import CandidateState
from ..domain.extraction import RequirementDraft, extract_for_slot, is_no_preference, usage_tags
from .brief_service import _req_dict, apply_drafts, brief_view
from .context import Ctx
from .decision_service import active_requirements

log = logging.getLogger(__name__)


def history(ctx: Ctx, research_id: str) -> list[Message]:
    return list(ctx.db.scalars(select(Message).where(Message.research_id == research_id).order_by(Message.created_at, Message.id)))


def _fmt_req(d: dict[str, Any]) -> str:
    return f"{'Must' if d['kind'] == 'hard' else 'Prefer'}: {d['description']}"


def _summarize_candidates_reply(ctx: Ctx, research: Research) -> str:
    cands = list(ctx.db.scalars(select(Candidate).where(Candidate.research_id == research.id).order_by(Candidate.created_at)))
    if not cands:
        return "Your purchasing brief is confirmed. You can start product research or add specific product URLs whenever you are ready."
    shortlisted = [c for c in cands if c.state == CandidateState.SHORTLISTED.value]
    active = [c for c in cands if c.state == CandidateState.ACTIVE.value]
    pending = [c for c in cands if c.state == CandidateState.PENDING.value]
    eliminated = [c for c in cands if c.state == CandidateState.ELIMINATED.value]
    lines = [
        f"Current evaluation summary: {len(shortlisted) + len(active)} viable in shortlist "
        f"({len(shortlisted)} user-shortlisted), {len(pending)} pending verification, {len(eliminated)} eliminated."
    ]
    if pending:
        lines.append(
            "Pending candidates waiting on missing or conflicting details: "
            + ", ".join(c.name for c in pending[:5])
            + ". Open any pending product to inspect what is unverified or request targeted research."
        )
    lines.append("Tell me if you want to adjust a requirement (such as budget or size) or update your shortlist.")
    return "\n".join(lines)


async def handle_message(
    ctx: Ctx,
    research: Research,
    text: str,
    agent: NeedsAnalysisAgent,
    recorder: Any = None,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    text = text.strip()
    prior = [(m.role, m.content) for m in history(ctx, research.id)]
    ctx.db.add(Message(research_id=research.id, role="user", content=text, created_at=ctx.now))
    if research.title == "New research":
        research.title = text[:80]

    cat_before = research.category
    analysis = await agent.analyze(prior, text, research.category)
    for w in analysis.warnings:
        log.warning("Needs analysis warning (session %s): %s", research.id, w)
    ex = analysis.extraction
    answered = set(research.answered_slots or [])
    asked = set(research.asked_slots or [])
    drafts: list[RequirementDraft] = list(ex.requirements)

    # --- answers to the questions we just asked ---------------------------------------
    pending: list[dict[str, str]] = list(research.pending_slots or [])
    covered_attrs = {d.attribute for d in drafts}
    profile = profile_for(research.category or ex.category)
    unparsed_answer = False
    for p in pending:
        key = p["key"]
        slot_def = next((s for s in profile.slots if s.key == key), None)
        answered.add(key)
        if is_no_preference(text) and len(pending) == 1:
            continue
        slot_drafts = extract_for_slot(key, text, research.category or ex.category) if len(pending) == 1 else []
        drafts += [d for d in slot_drafts if d.attribute not in covered_attrs]
        covered_attrs |= {d.attribute for d in slot_drafts}
        if slot_def and not any(a in covered_attrs for a in slot_def.covers) and not slot_def.needs_usage and not is_no_preference(text):
            unparsed_answer = True
    for key in ex.no_preference_slots:
        answered.add(key)
    if pending and unparsed_answer and not drafts:
        research.notes = [*(research.notes or []), f"Answer to '{pending[0]['question']}': {text}"]

    # --- brief ------------------------------------------------------------------------
    if not research.category and ex.category:
        research.category = ex.category
    if ex.usage:
        research.usage = list(dict.fromkeys([*(research.usage or []), *ex.usage]))
    was_confirmed = research.brief_confirmed_revision is not None
    before = {r.attribute + r.operator: r.value for r in active_requirements(ctx, research.id)}
    result = apply_drafts(ctx, research, drafts, "Extracted from conversation")
    changed_lines: list[str] = []
    brief_now = {r.id: r for r in active_requirements(ctx, research.id)}
    for rid in result["added"] + result["changed"]:
        r = brief_now[rid]
        old = before.get(r.attribute + r.operator)
        d = _req_dict(r)
        changed_lines.append(_fmt_req(d) + (f" (was {old})" if rid in result["changed"] and old is not None else ""))

    # --- next questions & early readiness ---------------------------------------------
    reqs = active_requirements(ctx, research.id)
    attrs = {r.attribute for r in reqs}
    u_tags = usage_tags(research.usage or [])
    ready = is_ready_for_research(research.category, u_tags, bool(research.usage), attrs, answered)
    slots: list[Slot] = missing_slots(
        research.category,
        u_tags,
        bool(research.usage),
        attrs,
        answered,
        asked,
        ctx.settings.max_questions_per_turn,
    )
    if ready:
        # Don't force optional/low-importance questions once critical specs are gathered.
        slots = [s for s in slots if s.importance >= CRITICAL_IMPORTANCE]
    elif profile_for(research.category) is GENERIC:
        room = ctx.settings.max_questions_per_turn - len(slots)
        extra = await agent.extra_questions(research.category, research.usage or [], sorted(attrs), room)
        slots += [Slot(q.slot, q.question, q.importance) for q in extra if q.slot not in asked and q.slot not in answered]

    if was_confirmed:
        slots = []  # a confirmed brief is edited, not re-interviewed
    ready_to_confirm = (not was_confirmed) and (ready or (bool(research.category) and bool(reqs) and not slots))
    research.pending_slots = [{"key": s.key, "question": s.question} for s in slots]
    research.asked_slots = sorted(asked | {s.key for s in slots})
    research.answered_slots = sorted(answered)

    # --- reply (user-safe, concise) ---------------------------------------------------
    parts: list[str] = []
    if changed_lines:
        parts.append("Here is what I updated in your requirements:\n" + "\n".join(f"- {l}" for l in changed_lines))
    if result["skipped_user_edited"]:
        parts.append("I kept the requirements you edited manually and did not overwrite them.")
    if any(e.kind in ("auto_eliminate", "auto_reopen") for e in result["decision_events"]):
        n_el = sum(e.kind == "auto_eliminate" for e in result["decision_events"])
        n_re = sum(e.kind == "auto_reopen" for e in result["decision_events"])
        parts.append(f"This change updated candidate evaluations: {n_re} reopened, {n_el} eliminated by a hard constraint.")
    if slots:
        parts.append("To narrow this down:\n" + "\n".join(f"{i + 1}. {s.question}" for i, s in enumerate(slots)))
    elif not was_confirmed and ready_to_confirm:
        parts.append(
            "I have enough information to draft your purchasing brief. Review the requirements summary, adjust anything if needed, and confirm it to start product research."
        )
    elif not was_confirmed and not research.category:
        parts.append("What type of product are you looking to buy (for example, a TV, laptop, or headphones), and what is your budget?")
    elif was_confirmed and not changed_lines:
        parts.append(_summarize_candidates_reply(ctx, research))
    elif not parts:
        parts.append("Noted. Your current requirements remain unchanged.")

    reply = "\n\n".join(parts)
    user_meta = {"questions": research.pending_slots, "ready_to_confirm": ready_to_confirm}
    ctx.db.add(Message(research_id=research.id, role="assistant", content=reply, created_at=ctx.now, meta=user_meta))
    ctx.db.flush()

    if recorder is not None:
        recorder.record_standalone(
            db=ctx.db,
            research_id=research.id,
            step="needs_analysis",
            agent_name="needs_analysis",
            status="completed",
            input_data={"message_chars": len(text), "category_before": cat_before, "was_confirmed": was_confirmed},
            output_data={
                "category": research.category,
                "added_requirements": result["added"],
                "changed_requirements": result["changed"],
                "questions_generated": [s.key for s in slots],
                "ready_to_confirm": ready_to_confirm,
            },
            validation={"mode": analysis.mode, "warnings": analysis.warnings},
            duration_ms=max(0, int((time.perf_counter() - t0) * 1000)),
        )

    return {
        "reply": reply,
        "questions": research.pending_slots,
        "ready_to_confirm": ready_to_confirm,
        "brief": brief_view(ctx, research),
    }
