"""Evidence storage with enforced provenance."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select

from ..db.models import Candidate, Evidence, Research
from ..domain.engine import EvidenceFact, latest_per_source
from ..domain.enums import EvidenceKind, SourceType
from ..domain.normalization import OFFER_KEYS, normalize_value, resolve_key
from .context import Ctx
from .decision_service import reevaluate_candidate
from .errors import DomainError

TIME_SENSITIVE = {EvidenceKind.OFFER.value, EvidenceKind.AVAILABILITY.value}


def add_evidence(
    ctx: Ctx, research: Research, cand: Candidate, *, kind: EvidenceKind, key: str, value: Any, source_type: SourceType, source_url: str | None = None,
    unit: str | None = None, source_name: str | None = None, passage: str | None = None, confidence: float = 0.8, retrieved_at: datetime | None = None,
    meta: dict[str, Any] | None = None, reevaluate: bool = True,
) -> Evidence:
    if not source_url and source_type != SourceType.USER_PROVIDED:
        raise DomainError("Evidence needs a source URL (only user-provided claims may omit it).", 422, "provenance_required")
    if not 0 <= confidence <= 1:
        raise DomainError("confidence must be between 0 and 1.", 422)
    when = retrieved_at or ctx.now
    if when > ctx.now:
        raise DomainError("retrieved_at cannot be in the future.", 422)
    canonical = resolve_key(key) or key
    if kind in (EvidenceKind.SPEC, EvidenceKind.OFFER):
        value = normalize_value(canonical, value)
        if value is None:
            raise DomainError(f"Value for '{key}' could not be interpreted.", 422, "invalid_value")
        if kind == EvidenceKind.OFFER:
            canonical = "price_try"
    ev = Evidence(
        research_id=research.id, candidate_id=cand.id, kind=kind.value, key=canonical, value=value, unit=unit, source_type=source_type.value, source_url=source_url,
        source_name=source_name, passage=passage, confidence=confidence, retrieved_at=when, meta=meta or {},
    )
    ctx.db.add(ev)
    ctx.db.flush()
    if reevaluate:
        reevaluate_candidate(ctx, research, cand)
    return ev


def evidence_dict(ctx: Ctx, e: Evidence) -> dict[str, Any]:
    sensitive = e.kind in TIME_SENSITIVE or e.key in OFFER_KEYS
    age_h = (ctx.now - e.retrieved_at).total_seconds() / 3600
    stale = sensitive and age_h > ctx.settings.price_freshness_hours
    return {
        "id": e.id, "candidate_id": e.candidate_id, "kind": e.kind, "key": e.key, "value": e.value, "unit": e.unit, "source_type": e.source_type, "source_url": e.source_url,
        "source_name": e.source_name, "passage": e.passage, "confidence": e.confidence, "retrieved_at": e.retrieved_at, "time_sensitive": sensitive,
        "age_hours": round(age_h, 2), "stale": stale,
        "freshness": ("historical" if stale else "current") if sensitive else "n/a", "meta": e.meta, "indexed": e.indexed,
    }


def list_evidence(ctx: Ctx, research_id: str, candidate_id: str | None = None, key: str | None = None, kind: str | None = None) -> list[Evidence]:
    q = select(Evidence).where(Evidence.research_id == research_id)
    if candidate_id:
        q = q.where(Evidence.candidate_id == candidate_id)
    if key:
        q = q.where(Evidence.key == (resolve_key(key) or key))
    if kind:
        q = q.where(Evidence.kind == kind)
    return list(ctx.db.scalars(q.order_by(Evidence.retrieved_at.desc())))


def spec_resolution(ctx: Ctx, cand_id: str) -> dict[str, dict[str, Any]]:
    """Per attribute: verified / conflicting / unknown, with values and evidence ids."""
    rows = list(ctx.db.scalars(select(Evidence).where(Evidence.candidate_id == cand_id, Evidence.kind.in_([EvidenceKind.SPEC.value, EvidenceKind.OFFER.value]))))
    facts = [EvidenceFact(id=e.id, key=e.key, value=e.value, source_type=SourceType(e.source_type), confidence=e.confidence, retrieved_at=e.retrieved_at, source_url=e.source_url, kind=e.kind) for e in rows]
    policy = ctx.policy
    out: dict[str, dict[str, Any]] = {}
    for key in sorted({f.key for f in facts}):
        cur = latest_per_source([f for f in facts if f.key == key])
        reliable = [f for f in cur if f.source_type in policy.reliable_sources and f.confidence >= policy.min_confidence]
        offer = key in OFFER_KEYS
        if offer:
            fresh = [f for f in reliable if ctx.now - f.retrieved_at <= policy.price_freshness]
            values = sorted({f.value for f in fresh})
            status = "unknown" if not reliable else ("stale" if not fresh else "verified")
            best = min(fresh, key=lambda f: f.value) if fresh else (min(reliable, key=lambda f: f.value) if reliable else None)
            out[key] = {"status": status, "value": best.value if best else None, "values": values, "evidence_ids": [f.id for f in (fresh or reliable)], "checked_at": best.retrieved_at if best else None}
            continue
        distinct = {_hashable(f.value) for f in reliable}
        status = "unknown" if not reliable else ("verified" if len(distinct) == 1 else "conflicting")
        out[key] = {"status": status, "value": reliable[0].value if len(distinct) == 1 else None, "values": [f.value for f in reliable], "evidence_ids": [f.id for f in reliable] or [f.id for f in cur]}
    return out


def _hashable(v: Any) -> Any:
    if isinstance(v, float):
        return round(v, 1)
    if isinstance(v, list):
        return tuple(sorted(map(str, v)))
    if isinstance(v, str):
        return v.casefold()
    return v
