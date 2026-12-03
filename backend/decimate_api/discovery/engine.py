"""Discovery Engine: orchestrates Research Planner -> Adapters -> Normalization/AI Classification -> Matching -> Persistence."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.orm import Session

if TYPE_CHECKING:
    from ..agents.toolkit import Toolkit
from ..config import Settings
from ..db.models import Candidate, Evidence, Source, utcnow
from ..domain.enums import EvidenceKind, SourceType
from ..domain.identity import same_product
from ..rag import RagUnavailable
from ..services import decision_service, evidence_service
from ..services.errors import DomainError
from .adapters import CredentialsMissing, get_adapter
from .http import AccessBlocked, BudgetExhausted, FetchFailed, PoliteHttpClient, RequestBudget, RobotsBlocked
from .models import DiscoveryReport, NormalizedProduct, RawListing, SourceReport
from .normalize import classify_with_ai, merge_products, normalize_listing
from .planner import plan_research
from .registry import ensure_default_sources, list_sources, record_source_outcome


def _load_plan_inputs(tk: Toolkit) -> tuple[str | None, list[str], list[dict[str, Any]], list[Source]]:
    with tk.ctx() as c:
        r = c.research(tk.research_id)
        reqs = [
            {
                "id": q.id,
                "attribute": q.attribute,
                "label": q.label,
                "kind": q.kind,
                "operator": q.operator,
                "value": q.value,
                "unit": q.unit,
            }
            for q in decision_service.active_requirements(c, r.id)
        ]
        ensure_default_sources(c.db, c.now)
        sources = list_sources(c.db)
        return r.category, list(r.usage or []), reqs, sources


def _match_existing_candidate(db: Session, research_id: str, p: NormalizedProduct) -> Candidate | None:
    for cand in db.scalars(select(Candidate).where(Candidate.research_id == research_id)):
        if same_product(cand.name, cand.model, p.name, p.model):
            return cand
    return None


def _evidence_exists(db: Session, cand_id: str, kind: str, key: str, value: Any, url: str) -> bool:
    rows = db.scalars(
        select(Evidence).where(
            Evidence.candidate_id == cand_id,
            Evidence.kind == kind,
            Evidence.key == key,
            Evidence.source_url == url,
        )
    )
    return any(e.value == value for e in rows)


async def run_source_discovery(
    tk: Toolkit,
    *,
    http_client: PoliteHttpClient | None = None,
) -> DiscoveryReport:
    """Execute automated multi-source product discovery for the current research session."""
    category, usage, reqs, sources = _load_plan_inputs(tk)
    now = tk.clock()
    plan = await plan_research(category, usage, reqs, sources, tk.settings, now, llm=tk.llm)

    tk.emitter.emit(
        "progress",
        f"Research plan ready for category '{plan.category}' ({len(plan.steps)} active source(s), {len(plan.skipped)} skipped).",
        "discovery",
        queries=plan.queries,
        steps=[s.source_key for s in plan.steps],
        skipped=[s.model_dump() for s in plan.skipped],
    )

    client = http_client or PoliteHttpClient(tk.settings, clock=tk.clock)
    sources_by_key = {s.key: s for s in sources}
    raw_listings: list[RawListing] = []
    source_reports: list[SourceReport] = []

    for step in plan.steps:
        src = sources_by_key[step.source_key]
        adapter = get_adapter(src.adapter)
        if adapter is None:
            continue
        req_start = client.requests_made
        budget = RequestBudget(step.max_pages + step.detail_limit + 2)
        status = "ok"
        error_msg: str | None = None
        notes: list[str] = []
        found: list[RawListing] = []

        try:
            found, notes = await adapter.discover(client, tk.settings, src, step, budget)
            raw_listings.extend(found)
            if not found:
                status = "partial"
                error_msg = "; ".join(notes) if notes else "No listings extracted."
        except CredentialsMissing as exc:
            status = "credentials_missing"
            error_msg = exc.message
        except RobotsBlocked as exc:
            status = "robots_blocked"
            error_msg = exc.message
        except AccessBlocked as exc:
            status = "blocked"
            error_msg = exc.message
        except BudgetExhausted as exc:
            status = "partial" if found else "error"
            error_msg = exc.message
        except FetchFailed as exc:
            status = "error"
            error_msg = exc.message
        except Exception as exc:  # noqa: BLE001
            status = "error"
            error_msg = f"{type(exc).__name__}: {exc}"

        requests_used = client.requests_made - req_start
        details_count = sum(1 for item in found if item.detail_level == "detail")

        with tk.ctx() as c:
            db_src = c.db.get(Source, src.id)
            if db_src is not None:
                record_source_outcome(
                    c.db,
                    db_src,
                    status=status,
                    method=step.method,
                    requests_made=requests_used,
                    listings_found=len(found),
                    products_extracted=len(found),
                    error=error_msg,
                    detail={"notes": notes, "queries": step.queries, "summary": f"{len(found)} listings via {step.method}"},
                    now=c.now,
                    cooldown_minutes=tk.settings.discovery_blocked_cooldown_minutes,
                    research_id=tk.research_id,
                    run_id=tk.emitter.run_id,
                    purpose="research",
                )

        tk.bump("sources_attempted")
        if status in ("ok", "partial") and found:
            tk.bump("sources_ok")
        if error_msg and status in ("blocked", "robots_blocked", "credentials_missing", "error"):
            tk.warn(f"Source '{src.name}' ({status}): {error_msg}", "discovery")

        sr = SourceReport(
            source_key=src.key,
            status=status,
            method=step.method,
            requests_made=requests_used,
            listings_found=len(found),
            details_fetched=details_count,
            error=error_msg,
            notes=notes,
        )
        source_reports.append(sr)
        tk.step_sources.append(
            {
                "source": src.key,
                "url": src.base_url,
                "ok": status in ("ok", "partial") and len(found) > 0,
                "status": status,
                "method": step.method,
                "products_found": len(found),
                "error": error_msg,
            }
        )

    normalized = [normalize_listing(r, plan.category) for r in raw_listings]
    ai_used, ai_warnings = await classify_with_ai(tk.llm, plan.category, plan.attributes_of_interest, normalized)
    merged, dupes_merged, conflicts_flagged = merge_products(normalized, plan.attributes_of_interest)

    candidates_created = 0
    candidates_updated = 0
    evidence_added = 0
    new_ev_ids: list[str] = []
    names_by_cid: dict[str, str] = {}

    with tk.ctx() as c:
        research = c.research(tk.research_id)
        for prod in merged:
            cand = _match_existing_candidate(c.db, research.id, prod)
            primary_url = prod.links[0].url if prod.links else None
            if cand is None:
                total = len(list(c.db.scalars(select(Candidate.id).where(Candidate.research_id == research.id))))
                if total >= tk.settings.target_candidates_max:
                    continue
                via = f"source:{prod.source_keys[0]}" if prod.source_keys else "research"
                cand = decision_service.add_candidate(
                    c,
                    research,
                    prod.name,
                    prod.brand,
                    prod.model,
                    primary_url,
                    via,
                )
                if prod.image_url:
                    cand.image_url = prod.image_url
                candidates_created += 1
            else:
                updated_meta = False
                if not cand.image_url and prod.image_url:
                    cand.image_url = prod.image_url
                    updated_meta = True
                if not cand.brand and prod.brand:
                    cand.brand = prod.brand
                    updated_meta = True
                if not cand.model and prod.model:
                    cand.model = prod.model
                    updated_meta = True
                if not cand.product_url and primary_url:
                    cand.product_url = primary_url
                    updated_meta = True
                if updated_meta:
                    candidates_updated += 1

            names_by_cid[cand.id] = cand.name

            for sp in prod.specs:
                if _evidence_exists(c.db, cand.id, EvidenceKind.SPEC.value, sp.key, sp.value, sp.source_url):
                    continue
                try:
                    ev = evidence_service.add_evidence(
                        c,
                        research,
                        cand,
                        kind=EvidenceKind.SPEC,
                        key=sp.key,
                        value=sp.value,
                        unit=sp.unit,
                        source_type=SourceType.RETAILER,
                        source_url=sp.source_url,
                        source_name=sp.source_key,
                        passage=f"{sp.raw_label}: {sp.raw_value}",
                        confidence=0.78 if prod.aggregator else 0.85,
                        retrieved_at=sp.retrieved_at,
                        meta={"mapping": sp.mapping, "source_key": sp.source_key},
                        reevaluate=False,
                    )
                except DomainError:
                    continue
                evidence_added += 1
                new_ev_ids.append(ev.id)

            for ov in prod.offers:
                offer_url = ov.offer_url or ov.observed_on
                if _evidence_exists(c.db, cand.id, EvidenceKind.OFFER.value, "price_try", ov.price_try, offer_url):
                    continue
                try:
                    ev = evidence_service.add_evidence(
                        c,
                        research,
                        cand,
                        kind=EvidenceKind.OFFER,
                        key="price_try",
                        value=ov.price_try,
                        unit="TRY",
                        source_type=SourceType.RETAILER,
                        source_url=offer_url,
                        source_name=ov.seller or ov.source_key,
                        passage=f"Price: {ov.price_try} TL ({ov.seller or ov.source_key})",
                        confidence=0.80 if not ov.aggregator else 0.78,
                        retrieved_at=ov.retrieved_at,
                        meta={
                            "seller": ov.seller,
                            "offer_url": ov.offer_url,
                            "observed_on": ov.observed_on,
                            "source_key": ov.source_key,
                            "aggregator": ov.aggregator,
                        },
                        reevaluate=False,
                    )
                except DomainError:
                    continue
                evidence_added += 1
                new_ev_ids.append(ev.id)

            decision_service.reevaluate_candidate(c, research, cand)

        ev_rows = [c.db.get(Evidence, eid) for eid in new_ev_ids]
        ev_rows = [r for r in ev_rows if r is not None]

    if tk.rag is not None and not tk._rag_off and ev_rows:
        try:
            await tk.rag.index_evidence(ev_rows, names_by_cid)
            with tk.ctx() as c:
                for eid in new_ev_ids:
                    row = c.db.get(Evidence, eid)
                    if row is not None:
                        row.indexed = True
        except RagUnavailable as exc:
            tk._rag_off = True
            tk.warn(f"RAG indexing disabled for this run: {exc}", "discovery")
        except Exception as exc:  # noqa: BLE001
            tk._rag_off = True
            tk.warn(f"RAG indexing skipped: {exc}", "discovery")

    tk.bump("candidates_created", candidates_created)
    tk.bump("evidence_added", evidence_added)
    tk.bump("duplicates_merged", dupes_merged)
    tk.bump("conflicts_flagged", conflicts_flagged)

    unmapped_count = sum(len(p.unmapped) for p in merged)
    return DiscoveryReport(
        plan=plan,
        sources=source_reports,
        products_extracted=len(raw_listings),
        merged_products=len(merged),
        candidates_created=candidates_created,
        candidates_updated=candidates_updated,
        evidence_added=evidence_added,
        duplicates_merged=dupes_merged,
        conflicts_flagged=conflicts_flagged,
        ai_used=ai_used,
        ai_warnings=ai_warnings,
        unmapped_labels=unmapped_count,
    )


async def test_source(
    db: Session,
    settings: Settings,
    source: Source,
    *,
    category: str = "tv",
    query: str | None = None,
    client: PoliteHttpClient | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Run a single bounded compliance + extraction check on a website source for Admin Panel."""
    ts = now or utcnow()
    adapter = get_adapter(source.adapter)
    if adapter is None:
        return {"ok": False, "status": "error", "error": f"Unknown adapter '{source.adapter}'."}

    http = client or PoliteHttpClient(settings, clock=lambda: ts)
    req_start = http.requests_made
    report: dict[str, Any]
    try:
        report = await adapter.test_connection(http, settings, source, category=category, query=query)
    except CredentialsMissing as exc:
        report = {"ok": False, "status": "credentials_missing", "robots_allowed": True, "error": exc.message, "listings_found": 0, "sample_products": []}
    except RobotsBlocked as exc:
        report = {"ok": False, "status": "robots_blocked", "robots_allowed": False, "error": exc.message, "listings_found": 0, "sample_products": []}
    except AccessBlocked as exc:
        report = {"ok": False, "status": "blocked", "robots_allowed": True, "http_status": exc.status, "error": exc.message, "listings_found": 0, "sample_products": []}
    except FetchFailed as exc:
        report = {"ok": False, "status": "error", "robots_allowed": True, "http_status": exc.status, "error": exc.message, "listings_found": 0, "sample_products": []}
    except Exception as exc:  # noqa: BLE001
        report = {"ok": False, "status": "error", "error": f"{type(exc).__name__}: {exc}", "listings_found": 0, "sample_products": []}

    requests_used = http.requests_made - req_start
    status = str(report.get("status") or ("ok" if report.get("ok") else "error"))
    source.last_test_at = ts
    source.last_test_ok = bool(report.get("ok"))
    source.last_test_report = report

    record_source_outcome(
        db,
        source,
        status=status,
        method=adapter.meta.access_method,
        requests_made=requests_used,
        listings_found=int(report.get("listings_found") or 0),
        products_extracted=len(report.get("sample_products") or []),
        error=report.get("error"),
        detail=report,
        now=ts,
        cooldown_minutes=settings.discovery_blocked_cooldown_minutes,
        purpose="test",
    )
    return report
