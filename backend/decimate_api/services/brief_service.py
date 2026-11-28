"""Purchasing brief: requirements, revisions, confirmation."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from ..db.models import BriefRevision, Requirement, Research
from ..domain.categories import unresolved_slots
from ..domain.engine import describe, RequirementSpec
from ..domain.enums import Operator, RequirementKind
from ..domain.extraction import RequirementDraft, usage_tags
from .context import Ctx
from .decision_service import active_requirements, reevaluate
from .errors import DomainError, NotFound


def _req_dict(r: Requirement) -> dict[str, Any]:
    spec = RequirementSpec(id=r.id, attribute=r.attribute, label=r.label, kind=RequirementKind(r.kind), operator=Operator(r.operator), value=r.value, unit=r.unit)
    return {
        "id": r.id, "attribute": r.attribute, "label": r.label or r.attribute, "kind": r.kind, "operator": r.operator, "value": r.value, "unit": r.unit,
        "rationale": r.rationale, "quote": r.quote, "source": r.source, "active": r.active, "description": describe(spec),
        "revision_added": r.revision_added, "revision_changed": r.revision_changed, "revision_removed": r.revision_removed,
    }


def brief_view(ctx: Ctx, research: Research) -> dict[str, Any]:
    reqs = active_requirements(ctx, research.id)
    attrs = {r.attribute for r in reqs}
    budget = next((r for r in reqs if r.attribute == "price_try" and r.operator == Operator.LTE.value), None)
    unresolved = [
        {"slot": s.key, "question": s.question, "importance": s.importance}
        for s in unresolved_slots(research.category, usage_tags(research.usage or []), bool(research.usage), attrs, set(research.answered_slots or []))
    ]
    return {
        "research_id": research.id,
        "revision": research.brief_revision,
        "confirmed": research.brief_confirmed_revision is not None,
        "confirmed_revision": research.brief_confirmed_revision,
        "confirmed_at": research.brief_confirmed_at,
        "category": research.category,
        "usage": research.usage or [],
        "budget": None if budget is None else {"max": budget.value, "currency": "TRY", "kind": budget.kind, "requirement_id": budget.id},
        "hard_constraints": [_req_dict(r) for r in reqs if r.kind == RequirementKind.HARD.value],
        "preferences": [_req_dict(r) for r in reqs if r.kind == RequirementKind.PREFERENCE.value],
        "unresolved": unresolved,
        "notes": research.notes or [],
    }


def _snapshot(ctx: Ctx, research: Research, reason: str, confirmed: bool) -> None:
    ctx.db.add(BriefRevision(research_id=research.id, revision=research.brief_revision, snapshot=_jsonable(brief_view(ctx, research)), reason=reason, confirmed=confirmed, created_at=ctx.now))


def _jsonable(d: dict[str, Any]) -> dict[str, Any]:
    import json

    return json.loads(json.dumps(d, default=str))


def _commit_change(ctx: Ctx, research: Research, changed: set[str], reason: str) -> list:
    """Bump the revision once per batch; if the brief is confirmed, edits apply immediately
    and only candidates affected by ``changed`` are re-evaluated."""
    research.brief_revision += 1
    for rid in changed:
        r = ctx.db.get(Requirement, rid)
        if r is not None:
            r.revision_changed = research.brief_revision
    events: list = []
    was_confirmed = research.brief_confirmed_revision is not None
    if was_confirmed:
        research.brief_confirmed_revision = research.brief_revision
        research.brief_confirmed_at = ctx.now
    ctx.db.flush()
    _snapshot(ctx, research, reason, was_confirmed)
    if was_confirmed and changed:
        events = reevaluate(ctx, research, changed)
    return events


def _same(r: Requirement, d: RequirementDraft) -> bool:
    return r.kind == d.kind.value and r.value == d.value and r.unit == d.unit


def apply_drafts(ctx: Ctx, research: Research, drafts: list[RequirementDraft], reason: str, source_override: str | None = None) -> dict[str, Any]:
    """Merge extracted requirements into the brief. Never overwrites a user-edited requirement."""
    existing = active_requirements(ctx, research.id)
    changed: set[str] = set()
    added: list[str] = []
    skipped: list[str] = []
    for d in drafts:
        src = source_override or d.source
        match = next((r for r in existing if r.attribute == d.attribute and r.operator == d.operator.value), None)
        if match is None:
            r = Requirement(research_id=research.id, attribute=d.attribute, label=d.label or d.attribute, kind=d.kind.value, operator=d.operator.value, value=d.value, unit=d.unit,
                            rationale=d.rationale, quote=d.quote, source=src, revision_added=research.brief_revision + 1, revision_changed=research.brief_revision + 1, created_at=ctx.now)
            ctx.db.add(r)
            ctx.db.flush()
            existing.append(r)
            added.append(r.id)
            changed.add(r.id)
        elif _same(match, d):
            continue
        elif match.source == "user" and src != "user":
            skipped.append(match.id)
        elif match.source != "inferred" and src == "inferred":
            skipped.append(match.id)
        else:
            match.kind, match.value, match.unit, match.rationale, match.quote, match.source = d.kind.value, d.value, d.unit, d.rationale or match.rationale, d.quote, src
            changed.add(match.id)
    events = _commit_change(ctx, research, changed, reason) if changed else []
    return {"added": added, "changed": sorted(changed - set(added)), "skipped_user_edited": skipped, "decision_events": events}


def get_requirement(ctx: Ctx, research: Research, requirement_id: str) -> Requirement:
    r = ctx.db.get(Requirement, requirement_id)
    if r is None or r.research_id != research.id:
        raise NotFound("Requirement")
    return r


def add_requirement(ctx: Ctx, research: Research, d: RequirementDraft) -> tuple[Requirement, list]:
    d = d.model_copy(update={"source": "user"})
    res = apply_drafts(ctx, research, [d], "Requirement added by user", source_override="user")
    ids = res["added"] or res["changed"]
    if not ids:
        existing = next((r for r in active_requirements(ctx, research.id) if r.attribute == d.attribute and r.operator == d.operator.value), None)
        if existing is None:
            raise DomainError("Requirement could not be added.", 422)
        existing.source = "user"
        return existing, []
    r = ctx.db.get(Requirement, ids[0])
    r.source = "user"
    return r, res["decision_events"]


def update_requirement(ctx: Ctx, research: Research, requirement_id: str, patch: dict[str, Any]) -> tuple[Requirement, list]:
    r = get_requirement(ctx, research, requirement_id)
    if not r.active:
        raise DomainError("Requirement was removed.", 409, "removed")
    changed = False
    for field in ("kind", "operator", "value", "unit", "label", "rationale"):
        if field in patch and patch[field] is not None and getattr(r, field) != (patch[field].value if hasattr(patch[field], "value") else patch[field]):
            v = patch[field]
            setattr(r, field, v.value if hasattr(v, "value") else v)
            changed = True
    if not changed:
        return r, []
    r.source = "user"
    events = _commit_change(ctx, research, {r.id}, "Requirement edited by user")
    return r, events


def remove_requirement(ctx: Ctx, research: Research, requirement_id: str) -> list:
    r = get_requirement(ctx, research, requirement_id)
    if not r.active:
        return []
    r.active = False
    research.brief_revision += 0
    r.revision_removed = research.brief_revision + 1
    return _commit_change(ctx, research, {r.id}, "Requirement removed by user")


def update_brief_meta(ctx: Ctx, research: Research, category: str | None, usage: list[str] | None, notes: list[str] | None) -> None:
    changed = False
    if category is not None and category != research.category:
        research.category, changed = category.strip().lower() or None, True
    if usage is not None and usage != research.usage:
        research.usage, changed = usage, True
    if notes is not None and notes != research.notes:
        research.notes, changed = notes, True
    if changed:
        _commit_change(ctx, research, set(), "Brief details edited by user")


def confirm_brief(ctx: Ctx, research: Research) -> dict[str, Any]:
    if not research.category:
        raise DomainError("Set the product category before confirming the brief.", 422, "category_required")
    if not active_requirements(ctx, research.id):
        raise DomainError("Add at least one requirement before confirming the brief.", 422, "requirements_required")
    research.brief_revision += 1
    research.brief_confirmed_revision = research.brief_revision
    research.brief_confirmed_at = ctx.now
    ctx.db.flush()
    _snapshot(ctx, research, "Brief confirmed by user", True)
    return brief_view(ctx, research)


def brief_history(ctx: Ctx, research_id: str) -> list[BriefRevision]:
    return list(ctx.db.scalars(select(BriefRevision).where(BriefRevision.research_id == research_id).order_by(BriefRevision.created_at)))
