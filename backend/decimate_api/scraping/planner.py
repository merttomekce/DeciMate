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
    "headphones": ("kulaklık", "headphones"),
    "monitor": ("monitör", "monitor"),
    "mechanical keyboard": ("mechanical keyboard", "mekanik klavye"),
    "wireless mouse": ("wireless mouse", "kablosuz mouse"),
    "coffee machine": ("coffee machine", "kahve makinesi"),
    "office chair": ("office chair", "ofis koltuğu"),
    "other": ("ürün", "product"),
}


def build_product_search_queries(brief: Brief, max_queries: int = 2) -> list[str]:
    """Generate clean website search queries containing ONLY product name/category — never specs or budget filters."""
    cat = (brief.category or "product").strip()
    if cat in _CAT_TERMS:
        first, second = _CAT_TERMS[cat]
        return list(dict.fromkeys(q for q in (first, second) if q))[:max_queries]
    return [cat]


def build_category_queries(brief: Brief, max_queries: int = 3) -> list[str]:
    """Return clean product-level queries without embedding specs or budget constraints."""
    return build_product_search_queries(brief, max_queries=max_queries)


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
    queries = build_product_search_queries(brief)

    steps: list[SourcePlanStep] = []
    skipped: list[SkippedSourceInfo] = []
    for src in sources:
        if not src.enabled:
            skipped.append(SkippedSourceInfo(source_key=src.key, reason="disabled"))
            continue
        effective_adapter_key = src.adapter
        if src.access_method != "official_api" and src.adapter != "sikayetvar":
            if src.scraping_strategy == "site_specific":
                effective_adapter_key = "site_specific"
            elif src.adapter == "site_specific" and src.scraping_strategy == "general":
                effective_adapter_key = "generic"
        adapter = get_adapter(effective_adapter_key)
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
        strategy = (
            "official_api"
            if src.access_method == "official_api"
            else ("site_specific" if src.scraping_strategy == "site_specific" else "general")
        )
        step = step.model_copy(update={"scraping_strategy": strategy, "adapter": adapter.meta.key})
        steps.append(step)

    return DiscoveryPlan(
        category=brief.category,
        target_attributes=target_attributes,
        queries=queries,
        steps=steps,
        skipped=skipped,
    )
