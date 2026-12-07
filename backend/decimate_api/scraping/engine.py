"""Discovery Coordinator: orchestrates planner -> adapters -> AI classifier -> matching -> evaluation & persistence."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from hashlib import sha256
import re
from typing import Any
from urllib.parse import urlparse

from ..budget_intent import normalized
from ..decisions import _record_evaluation, complete_research
from ..model_connection.config import ModelConnection
from ..model_connection.gateway import ModelGatewayPort
from ..product_needs import attribute_key
from ..research_models import AttributeEvidence, Brief, Candidate, DecisionEvent, Evidence, Research, now as utcnow
from ..research_store import ResearchStore
from .adapters import get_adapter
from .adapters.sikayetvar import SikayetvarAdapter, model_identity
from .classifier import classify_unmapped_specs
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
from .matching import merge_normalized_candidates, same_normalized_product
from .models import NormalizedCandidate, RawProductListing, SourceExecutionResult
from .normalize import normalize_listing
from .planner import plan_discovery
from .registry import ScrapingStore


def _evidence_id(candidate_id: str, field: str, source_url: str, suffix: str = "") -> str:
    digest = sha256(f"{candidate_id}|{field}|{source_url}|{suffix}".encode()).hexdigest()[:14]
    return f"{candidate_id}-{field}-{digest}"


_TEXT_FEATURE_SYNONYMS: dict[str, tuple[str, ...]] = {
    "wireless": ("wireless", "kablosuz", "bluetooth", "2.4 ghz", "2.4ghz"),
    "kablosuz": ("kablosuz", "wireless", "bluetooth", "2.4 ghz", "2.4ghz"),
    "wired": ("wired", "kablolu"),
    "kablolu": ("kablolu", "wired"),
    "bluetooth": ("bluetooth",),
}


def _slug_key(label: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", normalized(label)).strip("_")[:60] or "attribute"


def _candidate_to_domain(item: NormalizedCandidate, brief: Brief | None = None) -> Candidate:
    cid = "disc-" + sha256(f"{item.gtin or ''}|{item.model_code or ''}|{item.name.casefold()}".encode()).hexdigest()[:16]
    evidence: list[Evidence] = []
    attributes: list[AttributeEvidence] = []
    # Lowest current offer drives deterministic budget check; additional retailer offers stay visible with provenance
    for idx, ov in enumerate(item.offers):
        url = ov.offer_url or ov.observed_on
        if idx == 0:
            evidence.append(
                Evidence(
                    id=_evidence_id(cid, "price_try", url, str(idx)),
                    field="price_try",
                    value=ov.price_try,
                    raw_value=ov.raw_value,
                    unit="TL",
                    verification=ov.verification,
                    source_label=ov.seller or ov.source_label,
                    source_url=url,
                    source_id=ov.source_id,
                    quote=f"{ov.price_try:,.0f} TL ({ov.seller or ov.source_label})",
                    checked_at=ov.checked_at,
                    mode="live",
                    confidence=ov.confidence,
                )
            )
        else:
            attributes.append(
                AttributeEvidence(
                    id=_evidence_id(cid, "offer", url, str(idx)),
                    name="Retailer offer",
                    value=f"{ov.seller or ov.source_label}: {ov.price_try:,.0f} TL"[:240],
                    verification="verified",
                    source_label=ov.seller or ov.source_label,
                    source_url=url,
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

    existing_attr_sigs = {(a.key or _slug_key(a.name), a.value.casefold(), a.source_url) for a in attributes}
    for u in item.unmapped:
        raw_lbl = " ".join(u.raw_name.split()).strip()[:60]
        raw_val = " ".join(u.raw_value.split()).strip()[:240]
        if not raw_lbl or not raw_val:
            continue
        ukey = _slug_key(raw_lbl)
        sig = (ukey, raw_val.casefold(), u.source_url)
        if sig in existing_attr_sigs:
            continue
        existing_attr_sigs.add(sig)
        attributes.append(
            AttributeEvidence(
                id=_evidence_id(cid, ukey, u.source_url, raw_val),
                name=raw_lbl,
                value=raw_val,
                verification="inferred" if u.origin == "description_text" else "verified",
                source_label=u.source_label,
                source_url=u.source_url,
                quote=f"{raw_lbl}: {raw_val}"[:240],
                key=ukey,
                raw_name=raw_lbl,
                raw_value=raw_val,
                source_id=u.source_id,
                checked_at=u.checked_at,
                confidence=0.78 if u.origin != "description_text" else 0.65,
            )
        )

    if brief is not None and brief.requirements:
        combined_text = f"{item.name} {item.note}".strip()
        folded_text = normalized(combined_text)
        source_url = item.product_url or (item.source_urls[0] if item.source_urls else None)
        source_label = item.seller or (item.source_ids[0] if item.source_ids else "Scraped listing")
        for req in brief.requirements:
            req_slug = _slug_key(req.name)
            req_basic = attribute_key(req.name)
            if any((a.key == req_slug) or (attribute_key(a.name) == req_basic) for a in attributes):
                continue
            val_fold = " ".join(normalized(req.value).split())
            if val_fold in ("yes", "true", "var", "evet"):
                candidates_terms = [normalized(req.name)]
            else:
                candidates_terms = list(_TEXT_FEATURE_SYNONYMS.get(val_fold, (val_fold,)))
            matched_term = next(
                (t for t in candidates_terms if len(t) >= 3 and re.search(rf"\b{re.escape(t)}\b", folded_text)),
                None,
            )
            if matched_term:
                disp = req.value if val_fold not in ("yes", "true", "var", "evet") else "Yes"
                attributes.append(
                    AttributeEvidence(
                        id=_evidence_id(cid, req_slug, source_url or "", matched_term),
                        name=req.name[:60],
                        value=disp[:240],
                        verification="inferred",
                        source_label=source_label,
                        source_url=source_url,
                        quote=combined_text[:240],
                        key=req_slug,
                        raw_name=req.name[:60],
                        raw_value=matched_term[:240],
                        confidence=0.65,
                    )
                )

    return Candidate(
        id=cid,
        name=item.name[:240],
        brand=item.brand[:240] if item.brand else None,
        model_code=item.model_code[:240] if item.model_code else None,
        gtin=item.gtin,
        image_url=item.image_url,
        seller=item.seller[:240] if item.seller else None,
        product_url=item.product_url,
        source_urls=item.source_urls[:12],
        note=item.note[:240],
        evidence=evidence,
        attributes=attributes,
    )


def _merge_into_existing(existing: Candidate, incoming: Candidate) -> int:
    """Merge newly discovered metadata/evidence/attributes into an existing Candidate without losing history."""
    added = 0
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
    if not existing.product_url and incoming.product_url:
        existing.product_url = incoming.product_url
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
                    offer_sig = ("seller_offer", offer_val.casefold(), lowest.source_url)
                    if offer_sig not in attr_sigs:
                        attr_sigs.add(offer_sig)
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
                    existing.seller = ev.source_label
                    added += 1
                else:
                    offer_val = f"{ev.source_label}: {ev.value:,.0f} TL"[:240]
                    offer_sig = ("seller_offer", offer_val.casefold(), ev.source_url)
                    if offer_sig not in attr_sigs:
                        attr_sigs.add(offer_sig)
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
    return added


def _matches_existing_domain_candidate(existing: Candidate, incoming: NormalizedCandidate) -> bool:
    as_norm = NormalizedCandidate(
        name=existing.name,
        brand=existing.brand,
        model_code=existing.model_code,
        gtin=existing.gtin,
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
    ) -> dict[str, Any]:
        seq = 0
        try:
            loaded = self.store.get(research_id, owner)
            if loaded is None:
                raise RuntimeError("Research session disappeared.")
            state, _ = loaded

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
                progress_message=f"Searching {len(plan.steps)} configured source(s) for {state.brief.category}...",
            )

            # Step 2: Execute planned website adapters politely
            client = self.make_client()
            sources_by_key = {s.key: s for s in sources}
            all_normalized: list[NormalizedCandidate] = []
            source_results: list[SourceExecutionResult] = []
            had_success = False

            for step in plan.steps:
                src = sources_by_key[step.source_key]
                adapter = get_adapter(step.adapter)
                if adapter is None:
                    continue
                seq += 1
                s_start = utcnow()
                req_start = client.requests_made
                budget = RequestBudget(step.max_pages + step.detail_limit + 2)
                listings: list[RawProductListing] = []
                notes: list[str] = []
                status = "operational"
                error_msg: str | None = None

                try:
                    listings, notes = await adapter.discover(client, src, step, budget)
                    if not listings:
                        status = "error"
                        error_msg = "; ".join(notes) if notes else "No valid product records extracted."
                    else:
                        had_success = True
                except CredentialsMissingError as exc:
                    status = "credentials_required"
                    error_msg = exc.message
                except RobotsDisallowedError as exc:
                    status = "robots_blocked"
                    error_msg = exc.message
                except AccessRestrictedError as exc:
                    status = "restricted"
                    error_msg = exc.message
                except BudgetExceededError as exc:
                    status = "partial" if listings else "error"
                    error_msg = exc.message
                    if listings:
                        had_success = True
                except NetworkFetchError as exc:
                    status = "error"
                    error_msg = exc.message
                except Exception as exc:  # noqa: BLE001
                    status = "error"
                    error_msg = f"{type(exc).__name__}: {exc}"

                reqs_used = client.requests_made - req_start
                s_end = utcnow()
                ext_failures = 0 if listings else (1 if status == "error" else 0)
                spec_count = sum(len(l.specs) for l in listings)
                applied_notes = [n[len("applied_filter:"):] for n in notes if n.startswith("applied_filter:")]
                unsupported_notes = [n[len("unsupported_filter:"):] for n in notes if n.startswith("unsupported_filter:")]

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
                    validation_summary={
                        "specs_extracted": spec_count,
                        "scraping_strategy": step.scraping_strategy,
                        "applied_filters": applied_notes,
                        "unsupported_filters": unsupported_notes,
                        "notes": notes,
                    },
                    detail={
                        "scraping_strategy": step.scraping_strategy,
                        "queries": step.queries,
                        "paths": step.paths,
                        "applied_filters": applied_notes,
                        "unsupported_filters": unsupported_notes,
                        "notes": notes,
                    },
                    error=error_msg,
                    cooldown_minutes=self.cooldown_minutes,
                    started_at=s_start,
                    finished_at=s_end,
                )
                self.scraping_store.record_agent_event(
                    job_id=job_id,
                    research_id=research_id,
                    seq=seq,
                    step=f"source_scraping:{src.key}",
                    agent_name=f"Adapter:{adapter.meta.name}",
                    parent_step="research_planner",
                    status="completed" if listings else "failed",
                    input_data={
                        "source_key": src.key,
                        "scraping_strategy": step.scraping_strategy,
                        "method": step.method,
                        "queries": step.queries,
                        "paths": step.paths,
                    },
                    output_data={
                        "products_extracted": len(listings),
                        "specs_extracted": spec_count,
                        "applied_filters": applied_notes,
                        "unsupported_filters": unsupported_notes,
                        "notes": notes,
                    },
                    tools_called=[f"http.get:{src.key}" if step.method != "api_search" else f"api.search:{src.key}"],
                    sources_retrieved=[{"source_key": src.key, "url": src.base_url, "count": len(listings)}],
                    validation={"valid_products": len(listings), "failures": ext_failures},
                    error=error_msg,
                    started_at=s_start,
                    finished_at=s_end,
                )
                source_results.append(
                    SourceExecutionResult(
                        source_key=src.key,
                        status=status,
                        method=step.method,
                        scraping_strategy=step.scraping_strategy,
                        requests_made=reqs_used,
                        products_discovered=len(listings),
                        products_extracted=len(listings),
                        extraction_failures=ext_failures,
                        error=error_msg,
                        notes=notes,
                        applied_filters=[{"filter": item} for item in applied_notes],
                        unsupported_filters=unsupported_notes,
                    )
                )
                for item in listings:
                    all_normalized.append(normalize_listing(item, src.id))

            # Step 3: AI-assisted classification of unmapped fields (strictly guarded)
            seq += 1
            ai_t0 = utcnow()
            ai_used, ai_meta = await classify_unmapped_specs(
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
                tools_called=["model_gateway.complete"] if ai_used else [],
                sources_retrieved=[],
                validation={"rejected_unobserved": ai_meta.get("rejected_unobserved", 0), "mapped": ai_meta.get("mapped", 0)},
                error=None if ai_meta.get("status") != "failed" else str(ai_meta.get("reason")),
                started_at=ai_t0,
                finished_at=utcnow(),
            )

            # Step 4: Cross-source product matching, deduplication, and deterministic evaluation
            seq += 1
            eval_t0 = utcnow()
            merged, dupes_merged, conflicts_flagged = merge_normalized_candidates(all_normalized)

            review_documents = {}
            skipped = {item.source_key for item in plan.skipped}
            review_source = next((s for s in sources if s.adapter == "sikayetvar" and s.key not in skipped), None)
            if review_source and merged:
                adapter = get_adapter(review_source.adapter)
                assert isinstance(adapter, SikayetvarAdapter)
                identities = dict.fromkeys(identity for item in merged
                                           if (identity := model_identity(item.brand, item.name, item.model_code)))
                started = utcnow()
                budget = RequestBudget(8)
                status, error = "operational", None
                for brand, code in list(identities)[:2]:
                    try:
                        async for doc in adapter.reviews(client, brand, code, budget):
                            review_documents.setdefault((brand, code), []).append(doc)
                    except NetworkFetchError as exc:
                        if exc.status == 404:
                            continue
                        status, error = "error", exc.message
                        break
                    except (RobotsDisallowedError, AccessRestrictedError, BudgetExceededError) as exc:
                        status = "robots_blocked" if isinstance(exc, RobotsDisallowedError) else "restricted"
                        error = exc.message
                        break
                self.scraping_store.record_source_run(
                    review_source.id, job_id=job_id, research_id=research_id, purpose="research",
                    status=status, method="model_complaints", requests_made=budget.used,
                    products_discovered=0, products_extracted=0, extraction_failures=int(error is not None),
                    validation_summary={"review_count": sum(map(len, review_documents.values()))},
                    detail={"models_checked": list(identities)[:2]}, error=error,
                    started_at=started, finished_at=utcnow(), cooldown_minutes=self.cooldown_minutes,
                )

            loaded_latest = self.store.get(research_id, owner)
            if loaded_latest is None:
                raise RuntimeError("Research session missing before persistence.")
            latest_state, latest_rev = loaded_latest

            created_cands: list[Candidate] = []
            updated_count = 0
            sources_to_save = []
            for norm in merged:
                existing = next((c for c in latest_state.candidates if _matches_existing_domain_candidate(c, norm)), None)
                domain_cand = _candidate_to_domain(norm, latest_state.brief)
                if existing is not None:
                    if _merge_into_existing(existing, domain_cand) > 0:
                        updated_count += 1
                        _record_evaluation(latest_state, existing)
                else:
                    created_cands.append(domain_cand)

                target = existing or domain_cand
                identity = model_identity(norm.brand, norm.name, norm.model_code)
                for doc in review_documents.get(identity, []):
                    if target.model_code and target.model_code not in (norm.model_code, doc.model_code):
                        continue
                    target.model_code = target.model_code or doc.model_code
                    sources_to_save.append((target.id, doc.model_copy(update={"model_code": target.model_code})))

            if created_cands:
                src_names = ", ".join(r.source_key for r in source_results if r.products_extracted > 0) or "configured sources"
                complete_research(latest_state, created_cands, source_label=src_names)
            elif updated_count > 0 or not latest_state.researched:
                latest_state.researched = True
                latest_state.refresh_pending = False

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
            if not self.store.save(latest_state, latest_rev, owner, sources=sources_to_save):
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
                },
                tools_called=["matching.merge", "compatibility.assess_compatibility", "decisions.evaluate"],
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

        client = self.make_client()
        sources = self.scraping_store.list_sources()
        urls = [u for u in (cand.product_url, *cand.source_urls) if u]
        enriched: list[RawProductListing] = []
        source_id_for_url: dict[str, str] = {}

        for url in urls[:3]:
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
            for m in merged:
                _merge_into_existing(cand, _candidate_to_domain(m))
            _record_evaluation(state, cand)
            state.history.append(
                DecisionEvent(
                    kind="evidence_collected",
                    candidate_id=cand.id,
                    reason="Re-checked product sources for unresolved requirements.",
                    evidence_ids=[e.id for e in cand.evidence],
                )
            )
            if not self.store.save(state, revision, owner):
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
        effective_key = src.adapter
        if src.access_method != "official_api" and src.adapter != "sikayetvar":
            if src.scraping_strategy == "site_specific":
                effective_key = "site_specific"
            elif src.adapter == "site_specific" and src.scraping_strategy == "general":
                effective_key = "generic"
        adapter = get_adapter(effective_key)
        if adapter is None:
            return {"ok": False, "status": "error", "error": f"Unknown adapter '{src.adapter}'."}

        client = self.make_client()
        t0 = utcnow()
        req0 = client.requests_made
        try:
            report = await adapter.test_connection(client, src, category=category, query=query)
        except CredentialsMissingError as exc:
            report = {"ok": False, "status": "credentials_required", "robots_allowed": True, "listings_found": 0, "sample_products": [], "error": exc.message}
        except RobotsDisallowedError as exc:
            report = {"ok": False, "status": "robots_blocked", "robots_allowed": False, "listings_found": 0, "sample_products": [], "error": exc.message}
        except AccessRestrictedError as exc:
            status_val = "temporarily_unavailable" if exc.status in (429, 503) else "restricted"
            report = {"ok": False, "status": status_val, "robots_allowed": True, "http_status": exc.status, "listings_found": 0, "sample_products": [], "error": exc.message}
        except NetworkFetchError as exc:
            status_val = "temporarily_unavailable" if exc.status in (502, 503, 504) else "error"
            report = {"ok": False, "status": status_val, "robots_allowed": True, "http_status": exc.status, "listings_found": 0, "sample_products": [], "error": exc.message}
        except Exception as exc:  # noqa: BLE001
            report = {"ok": False, "status": "error", "listings_found": 0, "sample_products": [], "error": f"{type(exc).__name__}: {exc}"}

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
