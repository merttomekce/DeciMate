"""AI-assisted classification of unmapped scraped product attributes using the connected model.

Guarantees:
* Structured output is validated with Pydantic.
* Only raw labels and values actually observed on scraped candidates are classified.
* AI-mapped attributes are marked ``verification="inferred"`` so hard constraints remain
  ``pending`` until backed by deterministic/structured evidence.
"""

from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

from ..budget_intent import normalized
from ..model_connection.config import ModelConnection
from ..model_connection.gateway import ModelGatewayPort, ModelUnavailable
from .attributes import CANONICAL_ATTRIBUTES, attribute_display_label, canonical_attribute_key, normalize_attribute_value
from .models import NormalizedCandidate, NormalizedSpec, UnmappedSpec


class AILabelMapping(BaseModel):
    raw_label: str
    classification: Literal["spec", "feature", "seller_info", "irrelevant"]
    canonical_key: str | None = None


class AIClassificationOutput(BaseModel):
    mappings: list[AILabelMapping] = Field(default_factory=list, max_length=60)


def _strip_fence(text: str) -> str:
    t = text.strip()
    if t.startswith("```") and t.endswith("```") and "\n" in t:
        return t.split("\n", 1)[1][:-3].strip()
    return t


async def classify_unmapped_specs(
    gateway: ModelGatewayPort | None,
    connection: ModelConnection | None,
    category: str,
    target_attributes: list[str],
    candidates: list[NormalizedCandidate],
) -> tuple[bool, dict[str, Any]]:
    """Classify unmapped raw attributes across discovered candidates without inventing values."""
    if gateway is None or connection is None:
        return False, {"status": "skipped", "reason": "no_model_connected", "mapped": 0}

    samples: dict[str, str] = {}
    for cand in candidates:
        for u in cand.unmapped:
            lbl = u.raw_name.strip()
            if lbl and lbl not in samples:
                samples[lbl] = u.raw_value
            if len(samples) >= 35:
                break
        if len(samples) >= 35:
            break

    if not samples:
        return False, {"status": "skipped", "reason": "no_unmapped_fields", "mapped": 0}

    allowed = list(dict.fromkeys([*target_attributes, *(k for k in CANONICAL_ATTRIBUTES if k != "price_try")]))
    system = (
        "Classify raw product field labels for an e-commerce specification table. "
        "Return JSON matching {\"mappings\": [{\"raw_label\": str, \"classification\": "
        "\"spec\"|\"feature\"|\"seller_info\"|\"irrelevant\", \"canonical_key\": str|null}]}. "
        f"For canonical_key, choose ONLY from: {allowed}, or null. Do not invent values or labels. Return JSON only."
    )
    prompt = json.dumps(
        {
            "category": category,
            "raw_fields": [{"raw_label": k, "sample_value": v} for k, v in samples.items()],
        },
        ensure_ascii=False,
    )

    try:
        raw_reply = await gateway.complete(connection, system, prompt, max_tokens=1200)
        parsed = AIClassificationOutput.model_validate_json(_strip_fence(raw_reply))
    except (ModelUnavailable, TimeoutError, ValidationError, ValueError) as exc:
        return False, {"status": "failed", "reason": type(exc).__name__, "mapped": 0}

    observed_by_folded = {normalized(k): k for k in samples}
    decisions: dict[str, AILabelMapping] = {}
    rejected_hallucinations = 0
    for mapping in parsed.mappings:
        mf = normalized(mapping.raw_label)
        if mf not in observed_by_folded:
            rejected_hallucinations += 1
            continue
        decisions[mf] = mapping

    mapped_count = 0
    ignored_count = 0
    for cand in candidates:
        remaining: list[UnmappedSpec] = []
        existing_sigs = {(s.key, s.display_value.casefold(), s.source_url) for s in cand.specs}
        for u in cand.unmapped:
            dec = decisions.get(normalized(u.raw_name))
            if dec is None:
                remaining.append(u)
                continue
            if dec.classification in ("irrelevant", "seller_info"):
                ignored_count += 1
                continue
            allowed_set = set(allowed)
            key = canonical_attribute_key(dec.canonical_key or "") or (
                dec.canonical_key if dec.canonical_key in allowed_set or dec.canonical_key in CANONICAL_ATTRIBUTES else None
            )
            if key and key != "price_try":
                display_val, scalar, unit = normalize_attribute_value(key, u.raw_value)
                if display_val:
                    sig = (key, display_val.casefold(), u.source_url)
                    if sig not in existing_sigs:
                        existing_sigs.add(sig)
                        disp_label = (
                            attribute_display_label(key)
                            if key in CANONICAL_ATTRIBUTES
                            else (u.raw_name.strip()[:60] or attribute_display_label(key))
                        )
                        cand.specs.append(
                            NormalizedSpec(
                                key=key,
                                display_label=disp_label,
                                display_value=display_val,
                                normalized_value=scalar,
                                unit=unit,
                                raw_name=u.raw_name,
                                raw_value=u.raw_value,
                                source_id=u.source_id,
                                source_label=u.source_label,
                                source_url=u.source_url,
                                checked_at=u.checked_at,
                                verification="inferred",
                                confidence=0.70,
                            )
                        )
                        mapped_count += 1
                    continue
            remaining.append(u)
        cand.unmapped = remaining

    return True, {
        "status": "completed",
        "labels_evaluated": len(samples),
        "mapped": mapped_count,
        "ignored": ignored_count,
        "rejected_unobserved": rejected_hallucinations,
    }
