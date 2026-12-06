"""Category-aware Research Planner: translates confirmed briefs into queries, attributes, and source steps."""

from __future__ import annotations

from datetime import UTC, datetime

from ..research_models import Brief
from .adapters import get_adapter
from .adapters.base import SourceConfigRecord
from .attributes import canonical_attribute_key, category_attributes
from .models import DiscoveryPlan, SkippedSourceInfo, SourcePlanStep

_CAT_TERMS: dict[str, tuple[str, str]] = {
    "television": ("televizyon", "smart TV"),
    "laptop": ("laptop dizüstü bilgisayar", "laptop"),
    "smartphone": ("akıllı telefon", "smartphone"),
    "headphones": ("bluetooth kulaklık", "wireless headphones"),
    "monitor": ("monitör", "monitor"),
    "other": ("ürün", "product"),
}


def build_category_queries(brief: Brief, max_queries: int = 3) -> list[str]:
    tr_cat, en_cat = _CAT_TERMS.get(brief.category, (brief.category, brief.category))
    use_str = " ".join(brief.use_cases[:2]).strip()
    extra_terms: list[str] = []
    for req in brief.requirements:
        canon = canonical_attribute_key(req.name)
        if canon in ("ram", "storage", "processor", "gpu", "panel_type", "resolution", "refresh_rate", "noise_cancellation"):
            extra_terms.append(req.value)
    spec_hint = " ".join(extra_terms[:2]).strip()

    queries: list[str] = []
    first = " ".join(part for part in (
        f"{brief.min_screen_inches:g} inç" if brief.min_screen_inches else "",
        spec_hint,
        tr_cat,
        use_str,
    ) if part).strip()
    if first:
        queries.append(first)
    if brief.budget_try is not None:
        queries.append(f"{brief.budget_try} TL altı {tr_cat}".strip())
    queries.append(f"best {en_cat} {use_str}".strip())
    return list(dict.fromkeys(q for q in queries if q))[:max_queries]


def plan_discovery(
    brief: Brief,
    sources: list[SourceConfigRecord],
    *,
    now: datetime | None = None,
    detail_limit: int = 5,
) -> DiscoveryPlan:
    ts = now or datetime.now(UTC)
    req_keys = [
        canonical_attribute_key(req.name) or req.name.casefold().replace(" ", "_")
        for req in brief.requirements
    ]
    target_attributes = list(dict.fromkeys([*req_keys, *category_attributes(brief.category)]))
    queries = build_category_queries(brief)

    steps: list[SourcePlanStep] = []
    skipped: list[SkippedSourceInfo] = []
    for src in sources:
        if not src.enabled:
            skipped.append(SkippedSourceInfo(source_key=src.key, reason="disabled"))
            continue
        adapter = get_adapter(src.adapter)
        if adapter is None:
            skipped.append(SkippedSourceInfo(source_key=src.key, reason=f"unknown_adapter:{src.adapter}"))
            continue
        if src.blocked_until and src.blocked_until > ts:
            skipped.append(SkippedSourceInfo(source_key=src.key, reason=f"cooldown_until:{src.blocked_until.isoformat()}"))
            continue
        if src.categories and brief.category not in src.categories and "other" not in src.categories and "*" not in src.categories:
            skipped.append(SkippedSourceInfo(source_key=src.key, reason=f"category_not_supported:{brief.category}"))
            continue
        if src.adapter == "sikayetvar":
            continue  # Enrichment requires exact models from the discovery results.
        creds_ok, creds_msg = adapter.credentials_status(src)
        if not creds_ok:
            skipped.append(SkippedSourceInfo(source_key=src.key, reason=creds_msg or "credentials_required"))
            continue
        step = adapter.plan_step(src, brief, queries, detail_limit)
        if step is None:
            skipped.append(SkippedSourceInfo(source_key=src.key, reason=f"no_method_for_category:{brief.category}"))
            continue
        steps.append(step)

    return DiscoveryPlan(
        category=brief.category,
        target_attributes=target_attributes,
        queries=queries,
        steps=steps,
        skipped=skipped,
    )
