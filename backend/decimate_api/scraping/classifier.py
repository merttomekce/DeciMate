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
from ..model_connection.config import LocalConnection, ModelConnection
from ..model_connection.gateway import ModelGatewayPort, ModelUnavailable, model_json
from .attributes import CANONICAL_ATTRIBUTES, attribute_display_label, normalize_attribute_value
from .models import NormalizedCandidate, NormalizedSpec, UnmappedSpec


class AILabelMapping(BaseModel):
    raw_label: str
    classification: Literal["spec", "feature", "seller_info", "irrelevant"]
    canonical_key: str | None = None


class AIClassificationOutput(BaseModel):
    mappings: dict[str, Any] | list[Any] = Field(max_length=60)


def _parse_mappings(reply: str, observed: set[str]) -> tuple[dict[str, AILabelMapping], int, int]:
    """Validate entries independently so a bad field cannot erase unrelated matches."""
    rows = AIClassificationOutput.model_validate_json(model_json(reply)).mappings
    if isinstance(rows, dict):
        rows = [
            {"raw_label": label, "classification": "spec", "canonical_key": key}
            for label, key in rows.items()
        ]
    valid = {}
    invalid = unobserved = 0
    for row in rows:
        try:
            mapping = AILabelMapping.model_validate(row)
        except ValidationError:
            invalid += 1
            continue
        label = normalized(mapping.raw_label)
        if label not in observed:
            unobserved += 1
            continue
        key = mapping.canonical_key
        if key is not None and (key not in CANONICAL_ATTRIBUTES or key == "price_try"):
            invalid += 1
            continue
        valid[label] = mapping
    return valid, invalid, unobserved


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

    allowed = [k for k in dict.fromkeys([*target_attributes, *CANONICAL_ATTRIBUTES])
               if k in CANONICAL_ATTRIBUTES and k != "price_try"]
    system = (
        'Match product field labels to standard specifications. Return only a JSON object '
        'of the form {"mappings":{"original label":"canonical_key"}}. '
        'Copy each raw label exactly. Omit unrelated or uncertain fields. '
        'Do not return values. Use only these keys: ' + json.dumps(allowed)
    )
    prompt = json.dumps({"category": category, "raw_fields": samples}, ensure_ascii=False)
    observed = {normalized(k) for k in samples}
    # Retry invalid output once on a local model. Never add a paid provider call.
    attempts = 2 if isinstance(connection, LocalConnection) else 1
    for attempt in range(1, attempts + 1):
        meta = {"labels_evaluated": len(samples), "model_calls": attempt, "mapped": 0}
        try:
            raw_reply = await gateway.complete(connection, system, prompt, max_tokens=1200)
            decisions, invalid, unobserved = _parse_mappings(raw_reply, observed)
        except ValidationError as exc:
            reason = "invalid_json" if exc.errors()[0]["type"] == "json_invalid" else "invalid_format"
        except (ModelUnavailable, TimeoutError, ValueError) as exc:
            return False, {**meta, "status": "failed", "reason": type(exc).__name__}
        else:
            meta.update(rejected_invalid=invalid, rejected_unobserved=unobserved)
            if decisions or not (invalid or unobserved):
                break
            reason = "no_valid_mappings"
        if attempt == attempts:
            return False, {**meta, "status": "failed", "reason": reason}
        system += ' Reply with {"mappings":{}} if no fields match. No prose or markdown.'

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
            key = dec.canonical_key
            if key:
                display_val, scalar, unit = normalize_attribute_value(key, u.raw_value)
                if display_val:
                    sig = (key, display_val.casefold(), u.source_url)
                    if sig not in existing_sigs:
                        existing_sigs.add(sig)
                        cand.specs.append(
                            NormalizedSpec(
                                key=key,
                                display_label=attribute_display_label(key),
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
        **meta,
        "status": "completed",
        "mapped": mapped_count,
        "ignored": ignored_count,
    }
