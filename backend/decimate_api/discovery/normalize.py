"""Product normalization, AI-assisted classification (with hallucination guard), and cross-source merging."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from ..domain.categories import CANONICAL_HINTS
from ..domain.identity import same_product
from ..domain.normalization import CANONICAL, fold, normalize_value, resolve_key
from ..llm.base import LLMClient, LLMError, LLMUnavailable
from .models import (
    NormalizedProduct,
    OfferValue,
    RawListing,
    SourceLink,
    SpecValue,
    UnmappedField,
)


class _LabelMapping(BaseModel):
    raw_label: str
    classification: Literal["spec", "feature", "seller_info", "irrelevant"]
    canonical_key: str | None = None


class _ClassificationResponse(BaseModel):
    mappings: list[_LabelMapping] = Field(default_factory=list)


def _hashable(v: Any) -> Any:
    if isinstance(v, float):
        return round(v, 1)
    if isinstance(v, list):
        return tuple(sorted(map(str, v)))
    if isinstance(v, str):
        return fold(v)
    return v


def normalize_listing(raw: RawListing, category: str) -> NormalizedProduct:
    specs: list[SpecValue] = []
    unmapped: list[UnmappedField] = []
    seen_specs: set[tuple[str, Any, str]] = set()

    for sp in raw.specs:
        ckey = resolve_key(sp.label)
        if ckey and ckey != "price_try":
            val = normalize_value(ckey, sp.value)
            if val is not None:
                unit = CANONICAL[ckey].unit
                mapping: Literal["alias", "feature_flag"] = "feature_flag" if ckey == fold(sp.label) and CANONICAL[ckey].vtype == "bool" else "alias"
                sig = (ckey, _hashable(val), raw.page_url)
                if sig not in seen_specs:
                    seen_specs.add(sig)
                    specs.append(
                        SpecValue(
                            key=ckey,
                            value=val,
                            unit=unit,
                            raw_label=sp.label,
                            raw_value=sp.value,
                            source_key=raw.source_key,
                            source_url=raw.page_url,
                            retrieved_at=raw.retrieved_at,
                            mapping=mapping,
                        )
                    )
                continue
        unmapped.append(UnmappedField(source_key=raw.source_key, label=sp.label, value=sp.value))

    offers: list[OfferValue] = []
    seen_offers: set[tuple[float, str, str]] = set()
    for off in raw.offers:
        if off.price is None or off.price <= 0:
            continue
        cur = (off.currency or "TRY").upper()
        if cur not in ("TRY", "TL", "₺", ""):
            continue
        sig = (round(float(off.price), 2), off.seller or "", off.url or raw.url)
        if sig in seen_offers:
            continue
        seen_offers.add(sig)
        offers.append(
            OfferValue(
                price_try=float(off.price),
                seller=off.seller,
                offer_url=off.url or raw.url,
                availability=off.availability,
                source_key=raw.source_key,
                observed_on=raw.page_url,
                retrieved_at=raw.retrieved_at,
                aggregator=raw.aggregator,
            )
        )

    links = [SourceLink(source_key=raw.source_key, source_name=raw.source_name or raw.source_key, url=raw.url)]
    if raw.page_url and raw.page_url != raw.url:
        links.append(SourceLink(source_key=raw.source_key, source_name=raw.source_name or raw.source_key, url=raw.page_url))

    return NormalizedProduct(
        name=raw.name,
        brand=raw.brand,
        model=raw.model,
        gtin=raw.gtin,
        image_url=raw.image_url,
        category=category,
        specs=specs,
        offers=offers,
        links=links,
        unmapped=unmapped,
        source_keys=[raw.source_key],
        aggregator=raw.aggregator,
    )


async def classify_with_ai(
    llm: LLMClient | None,
    category: str,
    attributes_of_interest: list[str],
    products: list[NormalizedProduct],
) -> tuple[bool, list[str]]:
    """Classify remaining unmapped raw labels using the configured LLM without inventing any values."""
    if llm is None:
        return False, []

    samples: dict[str, str] = {}
    for p in products:
        for u in p.unmapped:
            k = u.label.strip()
            if k and k not in samples:
                samples[k] = u.value
            if len(samples) >= 40:
                break
        if len(samples) >= 40:
            break

    if not samples:
        return False, []

    allowed_keys = list(dict.fromkeys([*attributes_of_interest, *CANONICAL_HINTS.get(category, []), *CANONICAL.keys()]))
    label_lines = "\n".join(f"- {lbl}: {val}" for lbl, val in samples.items())
    system = (
        "You classify scraped product field labels for an e-commerce comparison engine. "
        "For each raw_label, assign classification in {spec, feature, seller_info, irrelevant} and, when it matches a canonical key, "
        f"pick canonical_key ONLY from: {allowed_keys}. Do not invent values or labels."
    )
    try:
        res = await llm.complete_json(
            system,
            f"Category: {category}\nRaw fields (label: sample value):\n{label_lines}",
            _ClassificationResponse,
        )
    except (LLMError, LLMUnavailable) as exc:
        return False, [f"AI field classification unavailable: {exc}"]

    # Hallucination guard: only act on labels actually present in our unmapped observations
    observed_folded = {fold(k): k for k in samples}
    decisions: dict[str, _LabelMapping] = {}
    for m in res.mappings:
        mf = fold(m.raw_label)
        if mf in observed_folded:
            decisions[mf] = m

    for p in products:
        still_unmapped: list[UnmappedField] = []
        url_fallback = p.links[0].url if p.links else ""
        # Find best timestamp from existing specs/offers or omit if none
        for u in p.unmapped:
            dec = decisions.get(fold(u.label))
            if dec is None:
                still_unmapped.append(u)
                continue
            if dec.classification == "irrelevant":
                if u.label not in p.irrelevant_labels:
                    p.irrelevant_labels.append(u.label)
                continue
            if dec.classification == "seller_info":
                still_unmapped.append(u)
                continue
            target_key = resolve_key(dec.canonical_key or "")
            if target_key and target_key != "price_try":
                val = normalize_value(target_key, u.value)
                if val is not None:
                    # Use observed raw value + source provenance; never trust invented values
                    src_url = next((l.url for l in p.links if l.source_key == u.source_key), url_fallback)
                    ts = next((s.retrieved_at for s in p.specs if s.source_key == u.source_key), None) or next(
                        (o.retrieved_at for o in p.offers if o.source_key == u.source_key),
                        None,
                    )
                    if ts is not None:
                        p.specs.append(
                            SpecValue(
                                key=target_key,
                                value=val,
                                unit=CANONICAL[target_key].unit,
                                raw_label=u.label,
                                raw_value=u.value,
                                source_key=u.source_key,
                                source_url=src_url,
                                retrieved_at=ts,
                                mapping="ai",
                            )
                        )
                        continue
            still_unmapped.append(u)
        p.unmapped = still_unmapped

    return True, []


def merge_products(
    products: list[NormalizedProduct],
    attributes_of_interest: list[str],
) -> tuple[list[NormalizedProduct], int, int]:
    """Deduplicate identical products across sources and flag cross-source spec conflicts."""
    merged: list[NormalizedProduct] = []
    duplicates_merged = 0

    for item in products:
        target: NormalizedProduct | None = None
        for existing in merged:
            if same_product(existing.name, existing.model, item.name, item.model, existing.gtin, item.gtin):
                target = existing
                break
        if target is None:
            merged.append(item.model_copy(deep=True))
            continue

        duplicates_merged += 1
        if len(item.name) > len(target.name) and not target.brand:
            target.name = item.name
        if not target.brand and item.brand:
            target.brand = item.brand
        if not target.model and item.model:
            target.model = item.model
        if not target.gtin and item.gtin:
            target.gtin = item.gtin
        if not target.image_url and item.image_url:
            target.image_url = item.image_url
        target.aggregator = target.aggregator and item.aggregator

        existing_spec_sigs = {(s.key, _hashable(s.value), s.source_url) for s in target.specs}
        for sp in item.specs:
            sig = (sp.key, _hashable(sp.value), sp.source_url)
            if sig not in existing_spec_sigs:
                existing_spec_sigs.add(sig)
                target.specs.append(sp)

        existing_offer_sigs = {(round(o.price_try, 2), o.seller or "", o.offer_url or o.observed_on) for o in target.offers}
        for ov in item.offers:
            sig = (round(ov.price_try, 2), ov.seller or "", ov.offer_url or ov.observed_on)
            if sig not in existing_offer_sigs:
                existing_offer_sigs.add(sig)
                target.offers.append(ov)

        seen_links = {l.url for l in target.links}
        for lnk in item.links:
            if lnk.url not in seen_links:
                seen_links.add(lnk.url)
                target.links.append(lnk)

        for sk in item.source_keys:
            if sk not in target.source_keys:
                target.source_keys.append(sk)
        target.unmapped.extend(item.unmapped)
        for lbl in item.irrelevant_labels:
            if lbl not in target.irrelevant_labels:
                target.irrelevant_labels.append(lbl)

    conflicts_flagged = 0
    for prod in merged:
        by_key: dict[str, set[Any]] = {}
        for sp in prod.specs:
            by_key.setdefault(sp.key, set()).add(_hashable(sp.value))
        prod.conflicts = sorted(k for k, vals in by_key.items() if len(vals) > 1)
        conflicts_flagged += len(prod.conflicts)

        present = {sp.key for sp in prod.specs}
        if prod.offers:
            present.add("price_try")
        if prod.brand:
            present.add("brand")
        prod.missing_attributes = [a for a in attributes_of_interest if a not in present]

    return merged, duplicates_merged, conflicts_flagged
