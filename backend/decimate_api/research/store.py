"""Persist extraction results: associate each product with the right candidate, store
claims with provenance, and keep wrong-variant evidence out."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import select

from ..db.models import Candidate, Evidence, Research
from ..domain.enums import EvidenceKind, SourceType
from ..domain.identity import same_product
from ..services import decision_service, evidence_service
from ..services.context import Ctx
from ..services.errors import DomainError
from .extract import ExtractedProduct, to_claims
from .sources import classify_url, confidence_for, is_aggregator
from .types import FetchedPage


@dataclass
class PersistStats:
    candidates_created: int = 0
    evidence_added: int = 0
    evidence_skipped_duplicate: int = 0
    claims_dropped: int = 0
    products_skipped_limit: int = 0
    candidate_ids: list[str] = field(default_factory=list)
    new_evidence_ids: list[str] = field(default_factory=list)


def match_candidate(ctx: Ctx, research_id: str, p: ExtractedProduct) -> Candidate | None:
    for c in ctx.db.scalars(select(Candidate).where(Candidate.research_id == research_id)):
        if same_product(c.name, c.model, p.name, p.model):
            return c
    return None


def persist_products(ctx: Ctx, research: Research, page: FetchedPage, products: list[ExtractedProduct], *, via: str = "research", provided_by_user: bool = False,
                     allow_new_candidates: bool = True, only_candidate: Candidate | None = None) -> PersistStats:
    st = PersistStats()
    for p in products:
        has_offers = bool(p.offers)
        stype, host = classify_url(page.final_url, has_offers)
        if provided_by_user and stype == SourceType.OTHER:
            stype = SourceType.USER_PROVIDED
        conf = confidence_for(stype, is_aggregator(host))
        if only_candidate is not None:
            if not same_product(only_candidate.name, only_candidate.model, p.name, p.model):
                continue  # evidence about a different product must not attach to this candidate
            cand = only_candidate
        else:
            cand = match_candidate(ctx, research.id, p)
            if cand is None:
                total = len(list(ctx.db.scalars(select(Candidate.id).where(Candidate.research_id == research.id))))
                if not allow_new_candidates or (total >= ctx.settings.target_candidates_max and not provided_by_user):
                    st.products_skipped_limit += 1
                    continue
                cand = decision_service.add_candidate(ctx, research, p.name, p.brand, p.model, p.url if p.url and urlparse(p.url).scheme else page.final_url, via)
                st.candidates_created += 1
        claims, dropped = to_claims(p)
        st.claims_dropped += dropped
        for cl in claims:
            if cl.kind == EvidenceKind.SPEC and _exists(ctx, cand.id, cl.key, cl.value, page.final_url):
                st.evidence_skipped_duplicate += 1
                continue
            try:
                ev = evidence_service.add_evidence(
                    ctx, research, cand, kind=cl.kind, key=cl.key, value=cl.value, unit=cl.unit, source_type=stype, source_url=page.final_url, source_name=cl.source_name or host,
                    passage=cl.passage, confidence=conf if cl.kind != EvidenceKind.REVIEW_POINT else min(conf, 0.5), retrieved_at=page.retrieved_at, meta={**cl.meta, "fetcher": page.fetcher, "provided_by_user": provided_by_user},
                    reevaluate=False,
                )
            except DomainError:
                st.claims_dropped += 1
                continue
            st.evidence_added += 1
            st.new_evidence_ids.append(ev.id)
        if cand.id not in st.candidate_ids:
            st.candidate_ids.append(cand.id)
        decision_service.reevaluate_candidate(ctx, research, cand)
    return st


def _exists(ctx: Ctx, cand_id: str, key: str, value: Any, url: str) -> bool:
    return any(e.value == value for e in ctx.db.scalars(select(Evidence).where(Evidence.candidate_id == cand_id, Evidence.key == key, Evidence.source_url == url)))
