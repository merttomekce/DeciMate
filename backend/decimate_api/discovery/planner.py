"""Research Planner: turns confirmed requirements into category-aware search plans and source steps."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from ..config import Settings
from ..db.models import Source
from ..domain.categories import CANONICAL_HINTS, profile_for
from ..domain.enums import Operator, RequirementKind
from ..llm.base import LLMClient, LLMError, LLMUnavailable
from .adapters import get_adapter
from .models import PlanStep, ResearchPlan, SkippedSource


class _QuerySuggestions(BaseModel):
    queries: list[str] = Field(default_factory=list)


_CAT_TERMS: dict[str, tuple[str, str]] = {
    "tv": ("televizyon", "smart TV"),
    "laptop": ("laptop notebook", "laptop"),
    "phone": ("akıllı telefon", "smartphone"),
    "headphones": ("bluetooth kulaklık", "wireless headphones"),
}


def deterministic_plan_queries(
    category_key: str,
    usage: list[str],
    requirements: list[dict[str, Any]],
    limit: int,
) -> list[str]:
    tr_cat, en_cat = _CAT_TERMS.get(category_key, (category_key, category_key))
    use_str = " ".join(u for u in usage if isinstance(u, str) and len(u) <= 24)[:40]

    budget = next(
        (
            r.get("value")
            for r in requirements
            if r.get("attribute") == "price_try" and r.get("operator") in (Operator.LTE.value, Operator.LT.value)
        ),
        None,
    )
    size = next(
        (
            r.get("value")
            for r in requirements
            if r.get("attribute") == "screen_size_in" and r.get("operator") in (Operator.GTE.value, Operator.GT.value)
        ),
        None,
    )
    ram = next(
        (
            r.get("value")
            for r in requirements
            if r.get("attribute") == "ram_gb" and r.get("operator") in (Operator.GTE.value, Operator.GT.value)
        ),
        None,
    )
    brand = next(
        (r.get("value") for r in requirements if r.get("attribute") == "brand" and r.get("operator") == Operator.EQ.value),
        None,
    )

    qs: list[str] = []
    base_tr = f"{(brand + ' ') if brand else ''}{int(size) if size else ''} {('inç ' if size else '')}{tr_cat} {use_str}".replace("  ", " ").strip()
    qs.append(base_tr)
    if ram:
        qs.append(f"{int(ram)} GB RAM {tr_cat} {use_str}".strip())
    if budget:
        qs.append(f"{int(float(budget))} TL altı {tr_cat}".strip())
    qs.append(f"best {en_cat} {('for ' + use_str) if use_str else ''}".replace("  ", " ").strip())
    return list(dict.fromkeys(q for q in qs if len(q) >= 3))[: max(1, limit)]


async def plan_research(
    category: str | None,
    usage: list[str],
    requirements: list[dict[str, Any]],
    sources: list[Source],
    settings: Settings,
    now: datetime,
    llm: LLMClient | None = None,
) -> ResearchPlan:
    profile = profile_for(category)
    cat_key = profile.name
    category_known = category is not None and cat_key != "generic"

    hard_attrs = list(dict.fromkeys(r["attribute"] for r in requirements if r.get("kind") == RequirementKind.HARD.value))
    pref_attrs = list(dict.fromkeys(r["attribute"] for r in requirements if r.get("kind") == RequirementKind.PREFERENCE.value))
    hint_attrs = CANONICAL_HINTS.get(cat_key, ["price_try", "brand"])
    attributes_of_interest = list(dict.fromkeys([*hard_attrs, *pref_attrs, *hint_attrs]))

    queries = deterministic_plan_queries(cat_key, usage, requirements, settings.max_search_queries)
    if llm is not None:
        brief_summary = "; ".join(f"{r.get('kind')}: {r.get('label')} {r.get('operator')} {r.get('value')}" for r in requirements)
        try:
            res = await llm.complete_json(
                f"Generate up to {settings.max_search_queries} concise Turkish/English retail catalog search queries "
                f"for category '{cat_key}' matching the brief. Plain keywords only, no operators.",
                f"Brief: {brief_summary or cat_key}\nUsage: {usage}",
                _QuerySuggestions,
            )
            ai_qs = [q.strip() for q in res.queries if 3 < len(q.strip()) < 90]
            if ai_qs:
                queries = list(dict.fromkeys([*ai_qs, *queries]))[: settings.max_search_queries]
        except (LLMError, LLMUnavailable):
            pass

    steps: list[PlanStep] = []
    skipped: list[SkippedSource] = []
    for src in sources:
        if not src.enabled:
            skipped.append(SkippedSource(source_key=src.key, reason="disabled"))
            continue
        adapter = get_adapter(src.adapter)
        if adapter is None:
            skipped.append(SkippedSource(source_key=src.key, reason=f"unknown_adapter:{src.adapter}"))
            continue
        if src.blocked_until and src.blocked_until > now:
            skipped.append(
                SkippedSource(
                    source_key=src.key,
                    reason=f"cooldown_until:{src.blocked_until.isoformat()}",
                )
            )
            continue
        cats = [c.lower() for c in (src.categories or [])]
        if cats and "*" not in cats and cat_key not in cats:
            skipped.append(SkippedSource(source_key=src.key, reason=f"category_not_supported:{cat_key}"))
            continue
        creds_ok, creds_msg = adapter.credentials_status(settings, src)
        if not creds_ok:
            skipped.append(SkippedSource(source_key=src.key, reason=creds_msg or "credentials_missing"))
            continue
        step = adapter.plan_step(src, cat_key, queries, requirements, settings.discovery_detail_pages_per_source)
        if step is None:
            skipped.append(SkippedSource(source_key=src.key, reason=f"no_method_for_category:{cat_key}"))
            continue
        # Pass serialized requirements in filters metadata for local pre-ranking before detail fetches
        step.filters = {**step.filters, "requirements": requirements}
        steps.append(step)

    return ResearchPlan(
        category=cat_key,
        category_known=category_known,
        attributes_of_interest=attributes_of_interest,
        hard_attributes=hard_attrs,
        preference_attributes=pref_attrs,
        queries=queries,
        steps=steps,
        skipped=skipped,
    )
