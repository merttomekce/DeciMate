"""Category-aware Research Planner: translates confirmed briefs into queries, attributes, and source steps."""

from __future__ import annotations

from datetime import UTC, datetime
import re

from ..research_models import Brief
from .adapters import get_adapter
from .adapters.base import SourceConfigRecord
from .attributes import canonical_attribute_key, category_attributes
from .models import (
    DEFAULT_MAX_PAGES_PER_SOURCE,
    DEFAULT_MAX_PRODUCTS_PER_SOURCE,
    MAX_PAGES_CAP,
    MAX_PRODUCTS_PER_SOURCE_CAP,
    DiscoveryPlan,
    SkippedSourceInfo,
    SourcePlanStep,
)

_CAT_TERMS: dict[str, tuple[str, str]] = {
    "television": ("televizyon", "smart TV"),
    "laptop": ("laptop", "laptop"),
    "smartphone": ("akıllı telefon", "smartphone"),
    "headphones": ("kulaklık", "headphones"),
    "earpods": ("earpods", "earpods"),
    "airpods": ("airpods", "airpods"),
    "monitor": ("monitör", "monitor"),
    "keyboard": ("klavye", "keyboard"),
    "mechanical keyboard": ("mekanik klavye", "mechanical keyboard"),
    "gaming keyboard": ("oyuncu klavyesi", "gaming keyboard"),
    "mouse": ("mouse", "mouse"),
    "wireless mouse": ("mouse", "mouse"),
    "foundation": ("fondöten", "foundation"),
    "concealer": ("kapatıcı", "concealer"),
    "mascara": ("maskara", "mascara"),
    "lipstick": ("ruj", "lipstick"),
    "blush": ("allık", "blush"),
    "powder": ("pudra", "powder"),
    "eyeshadow": ("far paleti", "eyeshadow"),
    "skincare": ("cilt bakımı", "skincare"),
    "skincare moisturizer": ("nemlendirici", "moisturizer"),
    "moisturizer": ("nemlendirici", "moisturizer"),
    "facial moisturizer": ("yüz nemlendirici", "facial moisturizer"),
    "face moisturizer": ("yüz nemlendirici", "face moisturizer"),
    "face cream": ("yüz kremi", "face cream"),
    "shampoo": ("şampuan", "shampoo"),
    "conditioner": ("saç kremi", "conditioner"),
    "hair care": ("saç bakımı", "hair care"),
    "personal care": ("kişisel bakım", "personal care"),
    "sunscreen": ("güneş kremi", "sunscreen"),
    "serum": ("cilt serumu", "serum"),
    "cleanser": ("yüz temizleme jeli", "cleanser"),
    "eyeliner": ("eyeliner", "eyeliner"),
    "lip gloss": ("dudak parlatıcısı", "lip gloss"),
    "lip pencil": ("dudak kalemi", "lip pencil"),
    "wireless headphones": ("kulaklık", "headphones"),
    "perfume": ("parfüm", "perfume"),
    "makeup": ("makyaj", "makeup"),
    "coffee machine": ("kahve makinesi", "coffee machine"),
    "office chair": ("ofis koltuğu", "office chair"),
    "marker": ("marker kalem", "marker"),
    "other": ("ürün", "product"),
}


def build_category_queries(brief: Brief, max_queries: int = 3) -> list[str]:
    """Return ONLY clean product search queries without mixing filter values (color, brand, price, connectivity)."""
    key = brief.category.casefold().strip()
    if key in _CAT_TERMS:
        tr_cat, en_cat = _CAT_TERMS[key]
        queries = [tr_cat]
        if en_cat.casefold() != tr_cat.casefold():
            queries.append(en_cat)
    else:
        queries = [brief.category.strip()]
        # Translate known English product noun suffixes for Turkish retail catalogs (preserve explicit model numbers!)
        if not re.search(r"\d", key):
            for en_term, (tr_term, _) in _CAT_TERMS.items():
                if len(en_term) >= 4 and en_term in key and tr_term.casefold() != en_term:
                    queries.insert(0, tr_term)
                    break
    return list(dict.fromkeys(q for q in queries if q and q.casefold() not in {"other", "product", "ürün"}))[:max_queries] or [brief.category]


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
        creds_ok, creds_msg = adapter.credentials_status(src)
        if not creds_ok:
            skipped.append(SkippedSourceInfo(source_key=src.key, reason=creds_msg or "credentials_required"))
            continue
        step = adapter.plan_step(src, brief, queries, detail_limit)
        if step is None:
            skipped.append(SkippedSourceInfo(source_key=src.key, reason=f"no_method_for_category:{brief.category}"))
            continue
        # Apply centralized pagination & per-source unique product caps (overridable via source.config)
        cfg = src.config or {}
        raw_pages = cfg.get("max_pages", DEFAULT_MAX_PAGES_PER_SOURCE)
        raw_prods = cfg.get("max_products", DEFAULT_MAX_PRODUCTS_PER_SOURCE)
        try:
            step.max_pages = max(1, min(int(raw_pages), MAX_PAGES_CAP))
        except (TypeError, ValueError):
            step.max_pages = DEFAULT_MAX_PAGES_PER_SOURCE
        try:
            step.max_products = max(1, min(int(raw_prods), MAX_PRODUCTS_PER_SOURCE_CAP))
        except (TypeError, ValueError):
            step.max_products = DEFAULT_MAX_PRODUCTS_PER_SOURCE
        if src.adapter == "generic":
            step.scraping_strategy = "general"
            step.filters = {}
        elif step.method == "api_search":
            step.scraping_strategy = "official_api"
        else:
            step.scraping_strategy = "site_specific"
            if brief.requirements and "requirements" not in step.filters:
                step.filters["requirements"] = [
                    {
                        "name": req.name,
                        "value": req.value,
                        "required": req.required,
                        "comparison": req.comparison,
                    }
                    for req in brief.requirements
                ]
        steps.append(step)

    return DiscoveryPlan(
        category=brief.category,
        target_attributes=target_attributes,
        queries=queries,
        steps=steps,
        skipped=skipped,
    )
