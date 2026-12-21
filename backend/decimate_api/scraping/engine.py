"""Discovery Coordinator: orchestrates planner -> adapters -> AI classifier -> matching -> evaluation & persistence."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from hashlib import sha256
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from ..decisions import _evaluate, _record_evaluation, complete_research
from ..listings import matching_offers
from ..model_connection.config import ModelConnection
from ..model_connection.gateway import ModelGatewayPort
from ..research_models import (
    AttributeEvidence, Candidate, CandidateOffer, DecisionEvent, Evidence, Research,
    normalize_availability_label, now as utcnow,
)
from ..research_store import ResearchStore
from .adapters import get_adapter
from .adapters.base import rank_listings_for_brief
from .classifier import classify_unmapped_specs
from .diagnostics import ScrapeDiagnosticsTracker, classify_scraping_exception, validate_raw_listings
from .feature_evaluator import evaluate_candidates_with_llm
from .review_analyzer import analyze_candidate_reviews
from .http import (
    AccessRestrictedError,
    BudgetExceededError,
    CredentialsMissingError,
    HostRateLimiter,
    NetworkFetchError,
    RequestBudget,
    RobotsDisallowedError,
    ScrapingHttpClient,
)
from .amazon_identity import conflicting_asin
from .matching import merge_normalized_candidates, same_normalized_product
from .models import DEFAULT_OVERALL_RESULT_LIMIT, NormalizedCandidate, RawProductListing, SourceExecutionResult
from .normalize import _is_noisy_unmapped_spec, normalize_listing
from .planner import plan_discovery
from .registry import ScrapingStore

_TRACKING_PARAMS = {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "tag", "linkcode", "psc", "th", "comparisonoffers", "ref", "qid", "sr"}


def _canonical_listing_url(url: str) -> str:
    parsed = urlparse(url)
    kept = [(k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=False) if k.casefold() not in _TRACKING_PARAMS]
    return urlunparse((parsed.scheme.lower(), parsed.netloc.lower(), parsed.path.rstrip("/"), "", urlencode(kept), ""))


def _dedupe_source_listings(listings: list[RawProductListing]) -> list[RawProductListing]:
    out: list[RawProductListing] = []
    seen_urls: set[str] = set()
    seen_names: set[tuple[str, str]] = set()
    for item in listings:
        cu = _canonical_listing_url(item.url)
        nk = ((item.brand or "").strip().casefold(), " ".join(item.name.casefold().split()))
        if cu in seen_urls or nk in seen_names:
            continue
        seen_urls.add(cu)
        seen_names.add(nk)
        out.append(item)
    return out


def _evidence_id(candidate_id: str, field: str, source_url: str, suffix: str = "") -> str:
    digest = sha256(f"{candidate_id}|{field}|{source_url}|{suffix}".encode()).hexdigest()[:14]
    return f"{candidate_id}-{field}-{digest}"


def _candidate_to_domain(item: NormalizedCandidate) -> Candidate:
    cid = "disc-" + sha256(f"{item.gtin or ''}|{item.model_code or ''}|{item.name.casefold()}".encode()).hexdigest()[:16]
    evidence: list[Evidence] = []
    attributes: list[AttributeEvidence] = []
    orig_price_try: float | None = None
    disc_pct: float | None = None
    # Lowest current offer drives deterministic budget check; additional retailer offers stay visible with provenance
    seen_alt_offers: set[tuple[str, float]] = set()
    alt_offer_count = 0
    for idx, ov in enumerate(item.offers):
        url = (ov.offer_url if ov.is_direct_retailer_url else None) or ov.observed_on
        label = ov.seller or ov.discovery_source or ov.source_label
        if idx == 0:
            seen_alt_offers.add((label.casefold(), round(ov.price_try, 2)))
            orig_price_try = ov.original_price_try
            disc_pct = ov.discount_pct
            evidence.append(
                Evidence(
                    id=_evidence_id(cid, "price_try", url, str(idx)),
                    field="price_try",
                    value=ov.price_try,
                    raw_value=ov.raw_value,
                    unit="TL",
                    verification=ov.verification,
                    source_label=label,
                    source_url=url,
                    source_id=ov.source_id,
                    quote=f"{ov.price_try:,.0f} TL ({label})",
                    checked_at=ov.checked_at,
                    mode="live",
                    confidence=ov.confidence,
                )
            )
            if orig_price_try and orig_price_try > ov.price_try:
                attributes.append(
                    AttributeEvidence(
                        id=_evidence_id(cid, "original_price", url, str(orig_price_try)),
                        name="Original price",
                        value=f"{orig_price_try:,.2f} TL"[:240],
                        verification="verified",
                        source_label=label,
                        source_url=url,
                        key="original_price",
                        raw_name="Original price",
                        raw_value=f"{orig_price_try} TRY"[:240],
                        normalized_value=orig_price_try,
                        unit="TL",
                        source_id=ov.source_id,
                        checked_at=ov.checked_at,
                        confidence=ov.confidence,
                    )
                )
            if disc_pct and disc_pct > 0:
                attributes.append(
                    AttributeEvidence(
                        id=_evidence_id(cid, "discount_pct", url, str(disc_pct)),
                        name="Discount",
                        value=f"{disc_pct:g}%"[:240],
                        verification="verified",
                        source_label=label,
                        source_url=url,
                        key="discount_pct",
                        raw_name="Discount",
                        raw_value=f"{disc_pct}%"[:240],
                        normalized_value=disc_pct,
                        unit="%",
                        source_id=ov.source_id,
                        checked_at=ov.checked_at,
                        confidence=ov.confidence,
                    )
                )
        else:
            sig = (label.casefold(), round(ov.price_try, 2))
            if sig in seen_alt_offers or alt_offer_count >= 6:
                continue
            seen_alt_offers.add(sig)
            alt_offer_count += 1
            attributes.append(
                AttributeEvidence(
                    id=_evidence_id(cid, "offer", url, f"{idx}-{ov.price_try}"),
                    name="Retailer offer",
                    value=f"{label}: {ov.price_try:,.0f} TL"[:240],
                    verification="verified",
                    source_label=label,
                    source_url=ov.offer_url if ov.is_direct_retailer_url else ov.observed_on,
                    quote=f"{ov.price_try:,.0f} TL"[:240],
                    key="seller_offer",
                    raw_name="Retailer offer",
                    raw_value=ov.raw_value[:240],
                    normalized_value=ov.price_try,
                    unit="TL",
                    source_id=ov.source_id,
                    checked_at=ov.checked_at,
                    confidence=ov.confidence,
                )
            )
    for sp in item.specs:
        if sp.key == "screen_inches":
            evidence.append(
                Evidence(
                    id=_evidence_id(cid, "screen_inches", sp.source_url, sp.raw_value),
                    field="screen_inches",
                    value=float(sp.normalized_value) if isinstance(sp.normalized_value, (int, float)) else None,
                    raw_value=sp.raw_value,
                    unit=sp.unit,
                    verification="conflicting" if sp.verification == "conflicting" else ("verified" if sp.verification == "verified" else "inferred"),
                    source_label=sp.source_label,
                    source_url=sp.source_url,
                    source_id=sp.source_id,
                    quote=f"{sp.raw_name}: {sp.raw_value}",
                    checked_at=sp.checked_at,
                    mode="live",
                    confidence=sp.confidence,
                )
            )
            continue
        attributes.append(
            AttributeEvidence(
                id=_evidence_id(cid, sp.key, sp.source_url, sp.display_value),
                name=sp.display_label,
                value=sp.display_value[:240],
                verification=sp.verification,
                source_label=sp.source_label,
                source_url=sp.source_url,
                quote=f"{sp.raw_name}: {sp.raw_value}"[:240],
                key=sp.key,
                raw_name=sp.raw_name[:60],
                raw_value=sp.raw_value[:240],
                normalized_value=sp.normalized_value,
                unit=sp.unit,
                source_id=sp.source_id,
                checked_at=sp.checked_at,
                confidence=sp.confidence,
            )
        )

    clean_avail = normalize_availability_label(item.availability)
    if clean_avail in ("In stock", "Out of stock", "Limited stock", "Pre-order"):
        attributes.append(
            AttributeEvidence(
                id=_evidence_id(cid, "availability", item.product_url or "", clean_avail),
                name="Availability",
                value=clean_avail,
                verification="verified",
                source_label=item.retailer_name or item.discovery_source or (item.source_ids[0] if item.source_ids else "source"),
                source_url=item.retailer_product_url or item.comparison_product_url or item.product_url,
                key="availability",
                raw_name="Availability",
                raw_value=clean_avail,
                normalized_value=clean_avail,
                source_id=item.source_ids[0] if item.source_ids else None,
            )
        )
    if item.variants:
        joined_variants = ", ".join(item.variants[:12])[:240]
        attributes.append(
            AttributeEvidence(
                id=_evidence_id(cid, "variants", item.product_url or "", joined_variants),
                name="Available variants",
                value=joined_variants,
                verification="verified",
                source_label=item.retailer_name or item.discovery_source or (item.source_ids[0] if item.source_ids else "source"),
                source_url=item.retailer_product_url or item.comparison_product_url or item.product_url,
                key="variants",
                raw_name="Available variants",
                raw_value=joined_variants,
                normalized_value=joined_variants,
                source_id=item.source_ids[0] if item.source_ids else None,
            )
        )

    existing_attr_keys = {(a.key or a.name.casefold(), a.source_url) for a in attributes}
    for unm in item.unmapped[:16]:
        if _is_noisy_unmapped_spec(unm.raw_name, unm.raw_value):
            continue
        raw_name_clean = unm.raw_name.strip()[:60]
        sig = (raw_name_clean.casefold(), unm.source_url)
        if sig in existing_attr_keys:
            continue
        existing_attr_keys.add(sig)
        attributes.append(
            AttributeEvidence(
                id=_evidence_id(cid, f"raw-{raw_name_clean.casefold()}", unm.source_url, unm.raw_value[:60]),
                name=raw_name_clean,
                value=unm.raw_value.strip()[:240],
                verification="verified",
                source_label=unm.source_label,
                source_url=unm.source_url,
                quote=f"{raw_name_clean}: {unm.raw_value}"[:240],
                raw_name=raw_name_clean,
                raw_value=unm.raw_value.strip()[:240],
                source_id=unm.source_id,
                checked_at=unm.checked_at,
                confidence=0.75,
            )
        )

    disc_source = item.discovery_source or (item.source_ids[0] if item.source_ids else None)
    disc_sources = list(dict.fromkeys([*item.discovery_sources, *([disc_source] if disc_source else [])]))
    cand_offers: list[CandidateOffer] = []
    seen_offer_ret: set[str] = set()
    for ov in sorted(item.offers, key=lambda o: (o.price_try, not o.is_direct_retailer_url)):
        ret_label = (ov.seller or ov.discovery_source or ov.source_label or "Retailer")[:240]
        rk = ret_label.casefold()
        if rk in seen_offer_ret or len(cand_offers) >= 6:
            continue
        seen_offer_ret.add(rk)
        cand_offers.append(
            CandidateOffer(
                retailer_name=ret_label,
                price_try=float(ov.price_try),
                retailer_product_url=ov.offer_url if (ov.is_direct_retailer_url and ov.offer_url) else None,
                original_offer_url=ov.original_offer_url,
                discovery_source=(ov.discovery_source or disc_source or "")[:240] or None,
                availability=clean_avail[:240] if clean_avail else None,
                is_direct=bool(ov.is_direct_retailer_url and ov.offer_url),
            )
        )
    return Candidate(
        id=cid,
        name=item.name[:240],
        brand=item.brand[:240] if item.brand else None,
        model_code=item.model_code[:240] if item.model_code else None,
        gtin=item.gtin,
        image_url=item.image_url,
        seller=item.retailer_name[:240] if item.retailer_name else None,
        product_url=item.retailer_product_url or item.comparison_product_url or item.product_url,
        source_name=disc_source[:240] if disc_source else None,
        discovery_source=disc_source[:240] if disc_source else None,
        discovery_sources=[s[:240] for s in disc_sources],
        retailer_name=item.retailer_name[:240] if item.retailer_name else None,
        retailer_product_url=item.retailer_product_url,
        comparison_product_url=item.comparison_product_url,
        original_offer_url=item.original_offer_url,
        offers=cand_offers,
        category=item.category_hint[:80] if item.category_hint else None,
        currency="TRY",
        original_price_try=orig_price_try,
        discount_pct=disc_pct,
        variants=item.variants[:30],
        availability=clean_avail[:240] if clean_avail else None,
        source_urls=item.source_urls[:12],
        note=item.note[:240],
        evidence=evidence,
        attributes=attributes,
        review_summary=item.review_summary,
        overall_review_sentiment=item.overall_review_sentiment,
        average_review_rating=item.average_review_rating,
        review_count=item.review_count,
        positive_aspects=[p[:240] for p in item.positive_aspects[:6]],
        negative_aspects=[p[:240] for p in item.negative_aspects[:6]],
        common_complaints=[p[:240] for p in item.common_complaints[:6]],
        review_analysis_confidence=item.review_analysis_confidence,
    )


def _merge_into_existing(existing: Candidate, incoming: Candidate,
                         refreshed_hosts: list[str] | None = None) -> int:
    """Merge newly discovered metadata/evidence/attributes into an existing Candidate without losing history."""
    added = 0
    if refreshed_hosts:
        hosts = set(refreshed_hosts)
        old_evidence = len(existing.evidence)
        old_attributes = len(existing.attributes)
        existing.evidence = [item for item in existing.evidence
                             if (urlparse(item.source_url).hostname if item.source_url else None) not in hosts
                             or item.mode != "live"]
        existing.attributes = [item for item in existing.attributes
                               if (urlparse(item.source_url).hostname if item.source_url else None) not in hosts
                               or not item.source_id]
        added += old_evidence - len(existing.evidence) + old_attributes - len(existing.attributes)
    if not existing.brand and incoming.brand:
        existing.brand = incoming.brand
    if not existing.model_code and incoming.model_code:
        existing.model_code = incoming.model_code
    if not existing.gtin and incoming.gtin:
        existing.gtin = incoming.gtin
    if not existing.image_url and incoming.image_url:
        existing.image_url = incoming.image_url
    if not existing.seller and incoming.seller:
        existing.seller = incoming.seller
    if not existing.retailer_name and incoming.retailer_name:
        existing.retailer_name = incoming.retailer_name
    if not existing.retailer_product_url and incoming.retailer_product_url:
        existing.retailer_product_url = incoming.retailer_product_url
    if not existing.comparison_product_url and incoming.comparison_product_url:
        existing.comparison_product_url = incoming.comparison_product_url
    if not existing.original_offer_url and incoming.original_offer_url:
        existing.original_offer_url = incoming.original_offer_url
    if incoming.offers:
        by_ret: dict[str, CandidateOffer] = {o.retailer_name.casefold(): o for o in existing.offers}
        for o in incoming.offers:
            rk = o.retailer_name.casefold()
            cur = by_ret.get(rk)
            if cur is None or (o.is_direct and not cur.is_direct) or (o.is_direct == cur.is_direct and o.price_try < cur.price_try):
                by_ret[rk] = o
                added += 1
        existing.offers = sorted(by_ret.values(), key=lambda o: (o.price_try, not o.is_direct))[:6]
    if not existing.discovery_source and incoming.discovery_source:
        existing.discovery_source = incoming.discovery_source
    existing.discovery_sources = list(dict.fromkeys([*existing.discovery_sources, *incoming.discovery_sources]))
    if not existing.product_url and incoming.product_url:
        existing.product_url = incoming.product_url
    if existing.retailer_product_url:
        existing.product_url = existing.retailer_product_url
    if not existing.source_name and incoming.source_name:
        existing.source_name = incoming.source_name
    if not existing.category and incoming.category:
        existing.category = incoming.category
    if not existing.availability and incoming.availability:
        existing.availability = incoming.availability
    if existing.original_price_try is None and incoming.original_price_try is not None:
        existing.original_price_try = incoming.original_price_try
    if existing.discount_pct is None and incoming.discount_pct is not None:
        existing.discount_pct = incoming.discount_pct
    if incoming.variants:
        existing.variants = list(dict.fromkeys([*existing.variants, *incoming.variants]))[:30]
    existing.source_urls = list(dict.fromkeys([*existing.source_urls, *incoming.source_urls]))[:12]

    ev_sigs = {(e.field, e.value, e.source_url) for e in existing.evidence}
    attr_sigs = {(a.key or a.name.casefold(), a.value.casefold(), a.source_url) for a in existing.attributes}
    for ev in incoming.evidence:
        if ev.field == "price_try" and ev.value is not None:
            cur_prices = [e for e in existing.evidence if e.field == "price_try" and e.value is not None]
            if cur_prices:
                lowest = min(cur_prices, key=lambda e: float(e.value or 0))
                if (ev.value, ev.source_url) == (lowest.value, lowest.source_url):
                    continue
                if float(ev.value) < float(lowest.value or 0):
                    offer_val = f"{lowest.source_label}: {lowest.value:,.0f} TL"[:240]
                    offer_sig = ("seller_offer", offer_val.casefold())
                    if offer_sig not in {(a.key, a.value.casefold()) for a in existing.attributes if a.key == "seller_offer"}:
                        attr_sigs.add(("seller_offer", offer_val.casefold(), lowest.source_url))
                        existing.attributes.append(
                            AttributeEvidence(
                                id=_evidence_id(existing.id, "offer", lowest.source_url or "", str(lowest.value)),
                                name="Retailer offer",
                                value=offer_val,
                                verification="verified",
                                source_label=lowest.source_label,
                                source_url=lowest.source_url,
                                key="seller_offer",
                                normalized_value=lowest.value,
                                unit="TL",
                            )
                        )
                    existing.evidence.remove(lowest)
                    existing.evidence.append(ev)
                    if incoming.retailer_name:
                        existing.retailer_name = incoming.retailer_name
                        existing.seller = incoming.retailer_name
                    if incoming.retailer_product_url:
                        existing.retailer_product_url = incoming.retailer_product_url
                        existing.product_url = incoming.retailer_product_url
                    added += 1
                else:
                    offer_val = f"{ev.source_label}: {ev.value:,.0f} TL"[:240]
                    if ("seller_offer", offer_val.casefold()) not in {(a.key, a.value.casefold()) for a in existing.attributes if a.key == "seller_offer"}:
                        attr_sigs.add(("seller_offer", offer_val.casefold(), ev.source_url))
                        existing.attributes.append(
                            AttributeEvidence(
                                id=_evidence_id(existing.id, "offer", ev.source_url or "", str(ev.value)),
                                name="Retailer offer",
                                value=offer_val,
                                verification="verified",
                                source_label=ev.source_label,
                                source_url=ev.source_url,
                                key="seller_offer",
                                normalized_value=ev.value,
                                unit="TL",
                            )
                        )
                        added += 1
                continue
        sig = (ev.field, ev.value, ev.source_url)
        if sig not in ev_sigs:
            ev_sigs.add(sig)
            existing.evidence.append(ev)
            added += 1

    for attr in incoming.attributes:
        sig = (attr.key or attr.name.casefold(), attr.value.casefold(), attr.source_url)
        if sig not in attr_sigs:
            attr_sigs.add(sig)
            existing.attributes.append(attr)
            added += 1
    if incoming.review_summary and (not existing.review_summary or (incoming.review_count or 0) >= (existing.review_count or 0)):
        existing.review_summary = incoming.review_summary
        existing.overall_review_sentiment = incoming.overall_review_sentiment
        existing.positive_aspects = list(incoming.positive_aspects)
        existing.negative_aspects = list(incoming.negative_aspects)
        existing.common_complaints = list(incoming.common_complaints)
        existing.review_analysis_confidence = incoming.review_analysis_confidence
        added += 1
    if incoming.average_review_rating is not None and (
        existing.average_review_rating is None or (incoming.review_count or 0) >= (existing.review_count or 0)
    ):
        existing.average_review_rating = incoming.average_review_rating
    if incoming.review_count is not None and (existing.review_count is None or incoming.review_count > existing.review_count):
        existing.review_count = incoming.review_count
    return added


def _matches_existing_domain_candidate(existing: Candidate, incoming: NormalizedCandidate) -> bool:
    if existing.listing_id:
        return False
    as_norm = NormalizedCandidate(
        name=existing.name,
        brand=existing.brand,
        model_code=existing.model_code,
        gtin=existing.gtin,
        product_url=existing.product_url,
        source_urls=existing.source_urls,
    )
    return same_normalized_product(as_norm, incoming)


class DiscoveryCoordinator:
    def __init__(
        self,
        store: ResearchStore,
        scraping_store: ScrapingStore,
        *,
        gateway: ModelGatewayPort | None = None,
        http_client_factory: Callable[[], ScrapingHttpClient] | None = None,
        cooldown_minutes: int = 60,
    ) -> None:
        self.store = store
        self.scraping_store = scraping_store
        self.gateway = gateway
        self.limiter = HostRateLimiter()
        self.http_client_factory = http_client_factory
        self.cooldown_minutes = cooldown_minutes
        self._tasks: dict[str, asyncio.Task[dict[str, Any]]] = {}

    def make_client(self) -> ScrapingHttpClient:
        if self.http_client_factory is not None:
            return self.http_client_factory()
        return ScrapingHttpClient(limiter=self.limiter)

    def is_running(self, research_id: str) -> bool:
        task = self._tasks.get(research_id)
        return task is not None and not task.done()

    def cancel_discovery(self, research_id: str) -> None:
        task = self._tasks.pop(research_id, None)
        if task is not None and not task.done():
            task.cancel()

    async def start_discovery(
        self,
        research_id: str,
        owner: str,
        connection: ModelConnection | None = None,
    ) -> dict[str, Any]:
        loaded = self.store.get(research_id, owner)
        if loaded is None:
            raise KeyError("Research session not found.")
        state, revision = loaded
        if not state.confirmed:
            raise ValueError("Confirm the brief before starting automated product discovery.")
        if self.is_running(research_id):
            latest = self.scraping_store.latest_job_for_research(research_id)
            return latest or {"id": state.discovery_job_id, "status": "running", "research_id": research_id}

        job_id = self.scraping_store.create_job(research_id, state.brief.category)
        state.discovery_status = "running"
        state.discovery_job_id = job_id
        state.discovery_turn_count = len(state.needs_turns)
        state.discovery_error = None
        if not self.store.save(state, revision, owner):
            raise RuntimeError("Research changed concurrently; reload and retry.")

        task = asyncio.create_task(self._execute_job(job_id, research_id, owner, connection))
        self._tasks[research_id] = task
        return self.scraping_store.get_job(job_id) or {"id": job_id, "status": "running", "research_id": research_id}

    async def _execute_job(
        self,
        job_id: str,
        research_id: str,
        owner: str,
        connection: ModelConnection | None,
        on_progress: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        def progress(message: str) -> None:
            self.scraping_store.update_job(job_id, progress_message=message)
            if on_progress:
                on_progress(message)

        seq = 0
        try:
            loaded = self.store.get(research_id, owner)
            if loaded is None:
                raise RuntimeError("Research session disappeared.")
            state, _ = loaded

            progress("Planning the search")
            # Step 1: Research Planner
            seq += 1
            t0 = utcnow()
            sources = self.scraping_store.list_sources()
            plan = plan_discovery(state.brief, sources, now=t0)
            self.scraping_store.record_agent_event(
                job_id=job_id,
                research_id=research_id,
                seq=seq,
                step="research_planner",
                agent_name="ResearchPlanner",
                parent_step=None,
                status="completed",
                input_data={
                    "category": state.brief.category,
                    "has_budget_max": state.brief.budget_try is not None,
                    "has_screen_min": state.brief.min_screen_inches is not None,
                    "requirements_count": len(state.brief.requirements),
                },
                output_data={
                    "queries": plan.queries,
                    "target_attributes": plan.target_attributes,
                    "planned_sources": [s.source_key for s in plan.steps],
                    "skipped_sources": [s.model_dump() for s in plan.skipped],
                },
                tools_called=["plan_discovery"],
                sources_retrieved=[],
                validation={"planned_count": len(plan.steps), "skipped_count": len(plan.skipped)},
                error=None,
                started_at=t0,
                finished_at=utcnow(),
            )
            self.scraping_store.update_job(
                job_id,
                queries=plan.queries,
                sources_planned=[s.source_key for s in plan.steps],
                sources_skipped=[s.model_dump() for s in plan.skipped],
                progress_message=f"Checking second-hand listings and {len(plan.steps)} web source(s) for {state.brief.category}...",
            )

            # Step 2: Execute planned website adapters concurrently across distinct hosts (bounded)
            client = self.make_client()
            sources_by_key = {s.key: s for s in sources}
            all_normalized: list[NormalizedCandidate] = []
            source_results: list[SourceExecutionResult] = []
            had_success = False
            source_sem = asyncio.Semaphore(4)

            async def _run_source(step_idx: int, step: Any) -> tuple[int, bool, list[NormalizedCandidate], SourceExecutionResult] | None:
                src = sources_by_key[step.source_key]
                adapter = get_adapter(src.adapter)
                if adapter is None:
                    return None
                async with source_sem:
                    progress(f"Checking {adapter.meta.name}")
                    s_start = utcnow()
                    req_start = client.requests_made
                    budget = RequestBudget(step.max_pages * 2 + step.detail_limit * 3 + 12)
                    listings: list[RawProductListing] = []
                    notes: list[str] = []
                    empty_result = False
                    status = "operational"
                    error_msg: str | None = None
                    error_kind: str | None = None
                    stage = "search"
                    rejected_products: list[dict[str, str]] = []
                    norm_items: list[NormalizedCandidate] = []
                    src_ok = False
                    diag = ScrapeDiagnosticsTracker(
                        website_name=src.name,
                        source_key=src.key,
                        search_query=step.queries[0] if step.queries else step.category,
                        scraper_type="generic" if src.adapter == "generic" else ("official_api" if step.method == "api_search" else "site_specific"),
                    )
                    diag.record("scraper_initialization", expected_content_found=True)
                    diag.record("search_request_creation", request_url=src.base_url, expected_content_found=True)

                    try:
                        raw_listings, notes = await adapter.discover(client, src, step, budget)
                        meta = client.last_fetch_meta
                        diag.record(
                            "search_request_execution",
                            request_url=str(meta.get("final_url") or meta.get("url") or src.base_url),
                            http_status=meta.get("status") if isinstance(meta.get("status"), int) else None,
                            content_type=str(meta.get("content_type") or ""),
                            expected_content_found=bool(raw_listings),
                        )
                        diag.record(
                            "search_result_retrieval",
                            request_url=str(meta.get("final_url") or src.base_url),
                            http_status=meta.get("status") if isinstance(meta.get("status"), int) else None,
                            content_type=str(meta.get("content_type") or ""),
                            expected_content_found=bool(raw_listings),
                            results_discovered=len(raw_listings),
                        )
                        diag.record("page_rendering", expected_content_found=True, results_discovered=len(raw_listings))
                        listings, rejected_products = validate_raw_listings(raw_listings)
                        listings = _dedupe_source_listings(listings)
                        if len(listings) > step.max_products:
                            listings = rank_listings_for_brief(
                                listings,
                                state.brief.budget_try,
                                state.brief.min_screen_inches,
                                step.queries,
                                step.max_products,
                            )
                        diag.record(
                            "product_element_discovery",
                            results_discovered=len(raw_listings),
                            products_extracted=len(listings),
                            expected_content_found=bool(listings),
                        )
                        diag.record(
                            "product_information_extraction",
                            results_discovered=len(raw_listings),
                            products_extracted=len(listings),
                            expected_content_found=bool(listings),
                            error_classification=None if listings else "empty_search_results",
                            failure_reason=None if listings else ("; ".join(notes) or "Zero valid products remained after validation."),
                        )
                        if not listings:
                            empty_result = True
                            status = "error"
                            stage = "product_information_extraction"
                            error_kind = "empty_search_results"
                            error_msg = "; ".join(notes) if notes else "No valid product records extracted."
                        else:
                            for item in listings:
                                try:
                                    norm_items.append(normalize_listing(item, src.id))
                                except Exception as n_exc:  # noqa: BLE001
                                    rejected_products.append({"name": item.name[:80], "url": item.url, "reason": f"normalization_error:{type(n_exc).__name__}"})
                            diag.record(
                                "product_normalization",
                                results_discovered=len(raw_listings),
                                products_extracted=len(listings),
                                products_normalized=len(norm_items),
                                expected_content_found=bool(norm_items),
                                error_classification=None if norm_items else "product_normalization_failure",
                                failure_reason=None if norm_items else "All extracted listings failed normalization.",
                            )
                            if norm_items:
                                stage = "completed"
                                src_ok = True
                                diag.record("final_result_delivery", products_extracted=len(listings), products_normalized=len(norm_items), expected_content_found=True)
                            else:
                                status = "error"
                                stage = "product_normalization"
                                error_kind = "product_normalization_failure"
                                error_msg = "All extracted listings failed normalization."
                    except (CredentialsMissingError, RobotsDisallowedError, AccessRestrictedError, BudgetExceededError, NetworkFetchError) as exc:
                        meta = client.last_fetch_meta
                        error_kind, error_msg = classify_scraping_exception(
                            exc,
                            http_status=getattr(exc, "status", None) or (meta.get("status") if isinstance(meta.get("status"), int) else None),
                        )
                        stage = getattr(exc, "stage", "search_request_execution")
                        diag.record(
                            stage,
                            request_url=str(getattr(exc, "url", None) or meta.get("final_url") or src.base_url),
                            http_status=getattr(exc, "status", None),
                            content_type=str(meta.get("content_type") or ""),
                            expected_content_found=False,
                            error_classification=error_kind,
                            failure_reason=error_msg,
                        )
                        if isinstance(exc, CredentialsMissingError):
                            status = "credentials_required"
                        elif isinstance(exc, RobotsDisallowedError):
                            status = "robots_blocked"
                        elif isinstance(exc, AccessRestrictedError):
                            status = "temporarily_unavailable" if exc.status in (429, 503) else "restricted"
                        elif isinstance(exc, BudgetExceededError):
                            status = "partial" if listings else "error"
                            if listings:
                                src_ok = True
                        else:
                            status = "error"
                    except Exception as exc:  # noqa: BLE001
                        status = "error"
                        stage = "product_information_extraction"
                        error_kind, error_msg = classify_scraping_exception(exc)
                        diag.record(stage, expected_content_found=False, error_classification=error_kind, failure_reason=error_msg)

                    reqs_used = client.requests_made - req_start
                    s_end = utcnow()
                    duration_ms = max(0, int((s_end - s_start).total_seconds() * 1000))
                    ext_failures = 0 if listings else (1 if status == "error" else 0)
                    spec_count = sum(len(l.specs) for l in listings)
                    review_count = sum(len(l.reviews) for l in listings)
                    products_with_reviews = sum(bool(l.reviews) for l in listings)
                    applied_filters = [n.removeprefix("applied_filter:") for n in notes if n.startswith("applied_filter:")]
                    unsupported_filters = [n.removeprefix("unsupported_filter:") for n in notes if n.startswith("unsupported_filter:")]

                    self.scraping_store.record_source_run(
                        src.id,
                        job_id=job_id,
                        research_id=research_id,
                        purpose="research",
                        status=status,
                        method=step.method,
                        requests_made=reqs_used,
                        products_discovered=len(listings),
                        products_extracted=len(listings),
                        extraction_failures=ext_failures,
                        validation_summary={"specs_extracted": spec_count, "reviews_extracted": review_count,
                                            "ratings_extracted": sum(len(n.ratings) for n in norm_items),
                                            "products_with_reviews": products_with_reviews,
                                            "products_discovered": len(listings), "notes": notes},
                        detail={
                            "queries": step.queries,
                            "paths": step.paths,
                            "scraping_strategy": step.scraping_strategy,
                            "stage": stage,
                            "error_kind": error_kind,
                            "error_classification": error_kind,
                            "duration_ms": duration_ms,
                            "products_normalized": len(norm_items),
                            "rejected_products": rejected_products[:20],
                            "applied_filters": applied_filters,
                            "unsupported_filters": unsupported_filters,
                            "notes": notes,
                            "stages": diag.to_list(),
                        },
                        error=error_msg,
                        cooldown_minutes=self.cooldown_minutes,
                        started_at=s_start,
                        finished_at=s_end,
                    )
                    event_status = (
                        "completed"
                        if listings
                        else "no_products"
                        if empty_result
                        else ("blocked" if status in ("restricted", "robots_blocked") else "failed")
                    )
                    self.scraping_store.record_agent_event(
                        job_id=job_id,
                        research_id=research_id,
                        seq=step_idx,
                        step=f"source_scraping:{src.key}",
                        agent_name=f"Adapter:{adapter.meta.name}",
                        parent_step="research_planner",
                        status=event_status,
                        input_data={
                            "source_key": src.key,
                            "method": step.method,
                            "scraping_strategy": step.scraping_strategy,
                            "queries": step.queries,
                            "paths": step.paths,
                        },
                        output_data={
                            "products_extracted": len(listings),
                            "specs_extracted": spec_count,
                            "stage": stage,
                            "duration_ms": duration_ms,
                            "applied_filters": applied_filters,
                            "unsupported_filters": unsupported_filters,
                            "notes": notes,
                        },
                        tools_called=[f"http.get:{src.key}" if step.method != "api_search" else f"api.search:{src.key}"],
                        sources_retrieved=[{"source_key": src.key, "url": src.base_url, "count": len(listings)}],
                        validation={"valid_products": len(listings), "failures": ext_failures},
                        error=error_msg,
                        started_at=s_start,
                        finished_at=s_end,
                    )
                    sr = SourceExecutionResult(
                        source_key=src.key,
                        status=status,
                        method=step.method,
                        scraping_strategy=step.scraping_strategy,
                        stage=stage,
                        error_kind=error_kind,
                        duration_ms=duration_ms,
                        applied_filters=applied_filters,
                        unsupported_filters=unsupported_filters,
                        requests_made=reqs_used,
                        products_discovered=len(listings),
                        products_extracted=len(listings),
                        extraction_failures=ext_failures,
                        error=error_msg,
                        notes=notes,
                    )
                    return step_idx, src_ok, norm_items, sr

            run_coros = [_run_source(seq + i + 1, st) for i, st in enumerate(plan.steps)]
            seq += len(plan.steps)
            results = await asyncio.gather(*run_coros)
            for item_res in results:
                if item_res is None:
                    continue
                _, src_ok, norm_items, sr = item_res
                if src_ok:
                    had_success = True
                source_results.append(sr)
                all_normalized.extend(norm_items)

            await client.aclose()

            # Step 3: AI-assisted classification of unmapped fields (strictly guarded)
            seq += 1
            progress("Checking extra product details")
            ai_t0 = utcnow()
            _, ai_meta = await classify_unmapped_specs(
                self.gateway,
                connection,
                state.brief.category,
                plan.target_attributes,
                all_normalized,
            )
            self.scraping_store.record_agent_event(
                job_id=job_id,
                research_id=research_id,
                seq=seq,
                step="ai_extraction_classifier",
                agent_name="AttributeClassifier",
                parent_step="research_planner",
                status=ai_meta.get("status", "skipped"),
                input_data={"candidate_count": len(all_normalized), "target_attributes": plan.target_attributes},
                output_data=ai_meta,
                tools_called=["model_gateway.complete"] * ai_meta.get("model_calls", 0),
                sources_retrieved=[],
                validation={"rejected_unobserved": ai_meta.get("rejected_unobserved", 0), "mapped": ai_meta.get("mapped", 0)},
                error=None if ai_meta.get("status") != "failed" else str(ai_meta.get("reason")),
                started_at=ai_t0,
                finished_at=utcnow(),
            )

            # Step 4: Cross-source product matching, deduplication, review analysis, and semantic/LLM evaluation
            seq += 1
            progress("Matching products to your requirements")
            eval_t0 = utcnow()
            merged, dupes_merged, conflicts_flagged = merge_normalized_candidates(all_normalized)

            rev_meta = await analyze_candidate_reviews(
                self.gateway,
                connection,
                state.brief.category,
                merged,
            )

            loaded_latest = self.store.get(research_id, owner)
            if loaded_latest is None:
                raise RuntimeError("Research session missing before persistence.")
            latest_state, latest_rev = loaded_latest

            created_cands: list[Candidate] = []
            updated_count = 0
            sources_to_save = []
            refreshed_source_hosts: set[tuple[str, str]] = set()
            for norm in merged:
                domain_cand = _candidate_to_domain(norm)
                existing = next((c for c in latest_state.candidates if c.id == domain_cand.id), None)
                if existing is None:
                    existing = next((c for c in latest_state.candidates if _matches_existing_domain_candidate(c, norm)), None)
                if existing is not None:
                    if _merge_into_existing(existing, domain_cand, norm.detail_checked_hosts) > 0:
                        updated_count += 1
                        _record_evaluation(latest_state, existing)
                else:
                    created_cands.append(domain_cand)

                target = existing or domain_cand
                refreshed_source_hosts.update((target.id, host) for host in norm.detail_checked_hosts)
                for doc in (*norm.ratings, *norm.reviews):
                    if target.model_code:
                        sources_to_save.append((target.id, doc.model_copy(update={"model_code": target.model_code})))

            local = matching_offers(self.store.engine, latest_state, owner)
            if created_cands:
                # Prioritize viable & preference-matching candidates and apply overall result cap
                if len(created_cands) > DEFAULT_OVERALL_RESULT_LIMIT:
                    _status_rank = {"shortlisted": 0, "active": 1, "pending": 2, "eliminated": 3}
                    for cand in created_cands:
                        _evaluate(latest_state, cand)
                    created_cands.sort(
                        key=lambda c: (
                            _status_rank.get(c.status, 3),
                            -len(c.preference_matches),
                            0 if c.retailer_product_url else 1,
                        )
                    )
                    created_cands = created_cands[:DEFAULT_OVERALL_RESULT_LIMIT]
                src_names = ", ".join(r.source_key for r in source_results if r.products_extracted > 0) or "configured sources"
                complete_research(latest_state, created_cands, source_label=src_names)
            elif updated_count > 0 or not latest_state.researched:
                latest_state.researched = True
                latest_state.refresh_pending = False

            eval_meta = await evaluate_candidates_with_llm(
                self.gateway,
                connection,
                latest_state.brief,
                latest_state.candidates,
                request_text=latest_state.request,
            )

            if local:
                complete_research(latest_state, local, source_label="DeciMate second-hand listings")
                created_cands.extend(local)

            if not had_success and not latest_state.candidates:
                err_summary = "; ".join(f"{r.source_key}: {r.error}" for r in source_results if r.error) or "No enabled website sources produced product results."
                latest_state.discovery_status = "failed"
                latest_state.discovery_error = err_summary
                job_status = "failed"
                job_error = err_summary
                progress_msg = "Discovery could not retrieve products from configured sources."
            else:
                latest_state.discovery_status = "completed"
                latest_state.discovery_error = None
                job_status = "completed"
                job_error = None
                progress_msg = f"Evaluated {len(latest_state.candidates)} product(s) from configured sources."

            latest_state.discovery_job_id = job_id
            # The overall product cap can drop candidates after reviews were collected.
            retained_ids = {c.id for c in latest_state.candidates}
            sources_to_save = [(cid, doc) for cid, doc in sources_to_save if cid in retained_ids]
            if not self.store.save(latest_state, latest_rev, owner, sources=sources_to_save,
                                   refreshed_source_hosts=refreshed_source_hosts):
                raise RuntimeError("Concurrent update during discovery persistence.")

            self.scraping_store.record_agent_event(
                job_id=job_id,
                research_id=research_id,
                seq=seq,
                step="product_matching_and_evaluation",
                agent_name="DecisionEngine",
                parent_step="ai_extraction_classifier",
                status="completed",
                input_data={"raw_normalized_count": len(all_normalized)},
                output_data={
                    "merged_count": len(merged),
                    "duplicates_merged": dupes_merged,
                    "candidates_created": len(created_cands),
                    "candidates_updated": updated_count,
                    "conflicts_flagged": conflicts_flagged,
                    "total_candidates": len(latest_state.candidates),
                    "review_analysis": rev_meta,
                    "feature_evaluation": eval_meta,
                },
                tools_called=["matching.merge", "review_analyzer.analyze", "feature_evaluator.evaluate", "compatibility.assess_compatibility", "decisions.evaluate"],
                sources_retrieved=[{"source_key": r.source_key, "status": r.status, "count": r.products_extracted} for r in source_results],
                validation={"conflicts_flagged": conflicts_flagged},
                error=job_error,
                started_at=eval_t0,
                finished_at=utcnow(),
            )

            self.scraping_store.update_job(
                job_id,
                status=job_status,
                progress_message=progress_msg,
                candidates_created=len(created_cands),
                candidates_updated=updated_count,
                conflicts_flagged=conflicts_flagged,
                error=job_error,
                finished_at=utcnow(),
            )
            return self.scraping_store.get_job(job_id) or {"id": job_id, "status": job_status}
        except Exception as exc:  # noqa: BLE001
            self.scraping_store.update_job(
                job_id,
                status="failed",
                progress_message="Discovery encountered an unexpected error.",
                error=f"{type(exc).__name__}: {exc}",
                finished_at=utcnow(),
            )
            loaded_err = self.store.get(research_id, owner)
            if loaded_err is not None:
                st, rev = loaded_err
                local = matching_offers(self.store.engine, st, owner)
                if local:
                    complete_research(st, local, source_label="DeciMate second-hand listings")
                st.discovery_status = "failed"
                st.discovery_job_id = job_id
                st.discovery_error = "Product discovery could not complete. Please retry."
                self.store.save(st, rev, owner)
            return {"id": job_id, "status": "failed", "error": str(exc)}
        finally:
            self._tasks.pop(research_id, None)

    async def recheck_candidate(
        self,
        research_id: str,
        owner: str,
        candidate_id: str,
        connection: ModelConnection | None = None,
    ) -> Research:
        loaded = self.store.get(research_id, owner)
        if loaded is None:
            raise KeyError("Research session not found.")
        state, revision = loaded
        cand = next((c for c in state.candidates if c.id == candidate_id), None)
        if cand is None:
            raise KeyError("Candidate not found.")
        if cand.listing_id:
            return state

        client = self.make_client()
        sources = self.scraping_store.list_sources()
        urls = list(dict.fromkeys(u for u in (cand.product_url, *cand.source_urls) if u))
        enriched: list[RawProductListing] = []
        source_id_for_url: dict[str, str] = {}

        for url in urls[:3]:
            if conflicting_asin(cand.model_code, url):
                continue
            host = (urlparse(url).hostname or "").lower()
            matching_src = next((s for s in sources if (urlparse(s.base_url).hostname or "").lower() == host and s.enabled), None)
            if matching_src is None:
                continue
            adapter = get_adapter(matching_src.adapter)
            if adapter is None:
                continue
            try:
                raw = await adapter.enrich_url(client, matching_src, url, RequestBudget(2))
                if raw is not None:
                    enriched.append(raw)
                    source_id_for_url[raw.page_url] = matching_src.id
            except Exception:  # noqa: BLE001
                continue

        if enriched:
            norms = [normalize_listing(r, source_id_for_url.get(r.page_url, r.source_key)) for r in enriched]
            await classify_unmapped_specs(self.gateway, connection, state.brief.category, [], norms)
            merged, _, _ = merge_normalized_candidates(norms)
            await analyze_candidate_reviews(self.gateway, connection, state.brief.category, merged)
            for m in merged:
                _merge_into_existing(cand, _candidate_to_domain(m))
            _record_evaluation(state, cand)
            await evaluate_candidates_with_llm(self.gateway, connection, state.brief, [cand], request_text=state.request)
            state.history.append(
                DecisionEvent(
                    kind="evidence_collected",
                    candidate_id=cand.id,
                    reason="Re-checked product sources for unresolved requirements.",
                    evidence_ids=[e.id for e in cand.evidence],
                )
            )
            review_sources = [
                (cand.id, doc.model_copy(update={"model_code": cand.model_code}))
                for item in merged for doc in (*item.ratings, *item.reviews) if cand.model_code
            ]
            refreshed = {(cid, doc.source_url.host) for cid, doc in review_sources
                         if doc.kind == "review" and doc.source_url.host}
            if not self.store.save(state, revision, owner, sources=review_sources, refreshed_source_hosts=refreshed):
                raise RuntimeError("Research changed in another request. Reload and retry.")
            return state

        # No direct product URL could be enriched; run general source discovery if possible
        await self.start_discovery(research_id, owner, connection)
        task = self._tasks.get(research_id)
        if task is not None:
            await task
        reloaded = self.store.get(research_id, owner)
        assert reloaded is not None
        return reloaded[0]

    async def test_source_availability(
        self,
        source_id: str,
        *,
        category: str = "television",
        query: str | None = None,
    ) -> dict[str, Any]:
        src = self.scraping_store.get_source(source_id)
        if src is None:
            raise KeyError("Website source not found.")
        adapter = get_adapter(src.adapter)
        if adapter is None:
            return {"ok": False, "status": "error", "error": f"Unknown adapter '{src.adapter}'."}

        client = self.make_client()
        t0 = utcnow()
        req0 = client.requests_made
        diag = ScrapeDiagnosticsTracker(
            website_name=src.name,
            source_key=src.key,
            search_query=query or category,
            scraper_type="generic" if src.adapter == "generic" else "site_specific",
        )
        diag.record("scraper_initialization", expected_content_found=True)
        try:
            report = await adapter.test_connection(client, src, category=category, query=query)
            meta = client.last_fetch_meta
            if "http_status" not in report and isinstance(meta.get("status"), int):
                report["http_status"] = meta["status"]
            if "url" not in report and meta.get("final_url"):
                report["url"] = meta["final_url"]
            diag.record(
                "search_result_retrieval",
                request_url=str(report.get("url") or src.base_url),
                http_status=report.get("http_status") if isinstance(report.get("http_status"), int) else None,
                content_type=str(meta.get("content_type") or ""),
                expected_content_found=bool(report.get("ok")),
                results_discovered=int(report.get("listings_found") or 0),
                products_extracted=int(report.get("listings_found") or 0),
                error_classification=None if report.get("ok") else "empty_search_results",
                failure_reason=report.get("error"),
            )
        except CredentialsMissingError as exc:
            ek, em = classify_scraping_exception(exc)
            diag.record("search_request_execution", request_url=src.base_url, expected_content_found=False, error_classification=ek, failure_reason=em)
            report = {"ok": False, "status": "credentials_required", "robots_allowed": True, "listings_found": 0, "sample_products": [], "error": exc.message, "error_classification": ek, "stage": "search_request_execution"}
        except RobotsDisallowedError as exc:
            ek, em = classify_scraping_exception(exc)
            diag.record("search_request_execution", request_url=exc.url or src.base_url, expected_content_found=False, error_classification=ek, failure_reason=em)
            report = {"ok": False, "status": "robots_blocked", "robots_allowed": False, "listings_found": 0, "sample_products": [], "error": exc.message, "error_classification": ek, "stage": exc.stage}
        except AccessRestrictedError as exc:
            status_val = "temporarily_unavailable" if exc.status in (429, 503) else "restricted"
            ek, em = classify_scraping_exception(exc, http_status=exc.status)
            diag.record(exc.stage, request_url=exc.url or src.base_url, http_status=exc.status, expected_content_found=False, error_classification=ek, failure_reason=em)
            report = {"ok": False, "status": status_val, "robots_allowed": True, "http_status": exc.status, "listings_found": 0, "sample_products": [], "error": exc.message, "error_classification": ek, "stage": exc.stage}
        except NetworkFetchError as exc:
            status_val = "temporarily_unavailable" if exc.status in (502, 503, 504) else "error"
            ek, em = classify_scraping_exception(exc, http_status=exc.status)
            diag.record(exc.stage, request_url=exc.url or src.base_url, http_status=exc.status, expected_content_found=False, error_classification=ek, failure_reason=em)
            report = {"ok": False, "status": status_val, "robots_allowed": True, "http_status": exc.status, "listings_found": 0, "sample_products": [], "error": exc.message, "error_classification": ek, "stage": exc.stage}
        except Exception as exc:  # noqa: BLE001
            ek, em = classify_scraping_exception(exc)
            diag.record("product_information_extraction", expected_content_found=False, error_classification=ek, failure_reason=em)
            report = {"ok": False, "status": "error", "listings_found": 0, "sample_products": [], "error": em, "error_classification": ek, "stage": "product_information_extraction"}
        finally:
            await client.aclose()
        report.setdefault("stages", diag.to_list())

        t1 = utcnow()
        status = str(report.get("status") or ("operational" if report.get("ok") else "error"))
        found_count = int(report.get("listings_found") or 0)
        self.scraping_store.record_source_run(
            src.id,
            job_id=None,
            research_id=None,
            purpose="test",
            status=status,
            method=adapter.meta.access_method,
            requests_made=client.requests_made - req0,
            products_discovered=found_count,
            products_extracted=found_count,
            extraction_failures=0 if report.get("ok") else 1,
            validation_summary={"sample_count": len(report.get("sample_products") or [])},
            detail=report,
            error=report.get("error"),
            cooldown_minutes=self.cooldown_minutes,
            started_at=t0,
            finished_at=t1,
        )
        updated = self.scraping_store.get_source(source_id)
        return {"source": updated.model_dump(mode="json") if updated else None, "report": report}
