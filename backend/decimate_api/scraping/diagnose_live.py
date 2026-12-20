"""Repeatable live website & generic scraping diagnostic runner (unmocked real HTTP requests).

Run from `backend/`:
    .venv\\Scripts\\python.exe -m decimate_api.scraping.diagnose_live
"""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

from ..research_adapters import extract_demo_brief
from ..research_models import Brief
from ..research_store import ResearchStore
from .adapters import get_adapter
from .adapters.base import SourceConfigRecord
from .diagnostics import ScrapeDiagnosticsTracker, classify_scraping_exception, validate_raw_listings
from .engine import DiscoveryCoordinator, _candidate_to_domain
from .http import AccessRestrictedError, HostRateLimiter, NetworkFetchError, RequestBudget, RobotsDisallowedError, ScrapingHttpClient
from .normalize import normalize_listing
from .planner import build_category_queries, plan_discovery
from .registry import ScrapingStore


async def _run_site_query(
    client: ScrapingHttpClient,
    src: SourceConfigRecord,
    user_query: str,
    *,
    detail_limit: int = 2,
    force_generic: bool = False,
) -> dict[str, Any]:
    brief = extract_demo_brief(user_query)
    queries = build_category_queries(brief)
    effective_src = src.model_copy(update={"adapter": "generic"}) if force_generic else src
    adapter = get_adapter(effective_src.adapter)
    assert adapter is not None
    scraper_type = "generic" if force_generic else "site_specific"
    tracker = ScrapeDiagnosticsTracker(
        website_name=src.name,
        source_key=src.key,
        search_query=queries[0] if queries else user_query,
        scraper_type=scraper_type,
    )
    tracker.record("scraper_initialization", expected_content_found=True)
    step = adapter.plan_step(effective_src, brief, queries, detail_limit=detail_limit)
    if step is None:
        return {
            "website": src.name,
            "source_key": src.key,
            "query": user_query,
            "strategy": scraper_type,
            "request_executed": False,
            "results_discovered": 0,
            "products_extracted": 0,
            "valid_normalized_products": 0,
            "frontend_contract_valid": False,
            "failure_stage": "search_request_creation",
            "error_classification": "integration_failure",
            "exact_error": f"Adapter returned no plan step for category '{brief.category}'.",
            "sample_products": [],
        }
    step = step.model_copy(update={"detail_limit": detail_limit})
    tracker.record("search_request_creation", request_url=src.base_url, expected_content_found=True)

    try:
        raw, notes = await adapter.discover(client, effective_src, step, RequestBudget(detail_limit + 4))
        meta = client.last_fetch_meta
        tracker.record(
            "search_request_execution",
            request_url=str(meta.get("final_url") or src.base_url),
            http_status=meta.get("status") if isinstance(meta.get("status"), int) else None,
            content_type=str(meta.get("content_type") or ""),
            expected_content_found=bool(raw),
            results_discovered=len(raw),
        )
        valid, rejected = validate_raw_listings(raw)
        norms = [normalize_listing(item, src.id) for item in valid]
        domain_cands = [_candidate_to_domain(n) for n in norms]
        tracker.record("product_normalization", results_discovered=len(raw), products_extracted=len(valid), products_normalized=len(norms), expected_content_found=bool(norms))
        fe_ok = all(bool(c.id and c.name and c.product_url) for c in domain_cands) and bool(domain_cands)
        err_cls = None if domain_cands else "empty_search_results"
        err_msg = None if domain_cands else ("; ".join(notes) or "Zero valid products returned.")
        return {
            "website": src.name,
            "source_key": src.key,
            "query": user_query,
            "detected_category": brief.category,
            "initial_search_query": step.queries[0] if step.queries else None,
            "strategy": scraper_type,
            "request_executed": True,
            "http_status": meta.get("status"),
            "results_discovered": len(raw),
            "products_extracted": len(valid),
            "rejected_count": len(rejected),
            "valid_normalized_products": len(norms),
            "frontend_contract_valid": fe_ok,
            "failure_stage": None if domain_cands else "product_information_extraction",
            "error_classification": err_cls,
            "exact_error": err_msg,
            "notes": notes,
            "sample_products": [
                {
                    "name": c.name,
                    "brand": c.brand,
                    "price": next((e.value for e in c.evidence if e.field == "price_try"), None),
                    "discovery_source": c.discovery_source,
                    "retailer_name": c.retailer_name,
                    "retailer_product_url": c.retailer_product_url,
                    "comparison_product_url": c.comparison_product_url,
                    "availability": c.availability,
                    "url": c.product_url,
                }
                for c in domain_cands[:3]
            ],
        }
    except (AccessRestrictedError, RobotsDisallowedError, NetworkFetchError) as exc:
        ek, em = classify_scraping_exception(exc, http_status=getattr(exc, "status", None))
        return {
            "website": src.name,
            "source_key": src.key,
            "query": user_query,
            "detected_category": brief.category,
            "initial_search_query": step.queries[0] if step.queries else None,
            "strategy": scraper_type,
            "request_executed": True,
            "http_status": getattr(exc, "status", None),
            "results_discovered": 0,
            "products_extracted": 0,
            "valid_normalized_products": 0,
            "frontend_contract_valid": False,
            "failure_stage": getattr(exc, "stage", "search_request_execution"),
            "error_classification": ek,
            "exact_error": em,
            "sample_products": [],
        }
    except Exception as exc:  # noqa: BLE001
        ek, em = classify_scraping_exception(exc)
        return {
            "website": src.name,
            "source_key": src.key,
            "query": user_query,
            "strategy": scraper_type,
            "request_executed": True,
            "results_discovered": 0,
            "products_extracted": 0,
            "valid_normalized_products": 0,
            "frontend_contract_valid": False,
            "failure_stage": "product_information_extraction",
            "error_classification": ek,
            "exact_error": em,
            "sample_products": [],
        }


async def run_diagnostics() -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as tmp:
        rstore = ResearchStore(Path(tmp) / "diag.sqlite3")
        try:
            rstore.start()
            sstore = ScrapingStore(rstore.engine)
            sstore.start()
            sources = {s.key: s for s in sstore.list_sources()}
            print("ACTIVE_SOURCES:", sorted(sources.keys()), "WATSONS_ACTIVE:", "watsons_tr" in sources)
            client = ScrapingHttpClient(limiter=HostRateLimiter(), timeout_seconds=18.0)
            try:
                site_tests = [
                    ("akakce", "Mechanical keyboard", 3),
                    ("fiyatgetir", "Mechanical keyboard", 2),
                    ("fiyatgetir", "Wireless headphones", 2),
                    ("fiyatgetir", "Laptop", 2),
                    ("fiyatgetir", "Foundation", 2),
                    ("fiyatgetir", "Moisturizer", 2),
                    ("cimri", "Mechanical keyboard", 0),
                    ("cimri", "Wireless headphones", 0),
                    ("sephora_tr", "Lipstick", 0),
                    ("sephora_tr", "Foundation", 0),
                    ("sephora_tr", "Mascara", 0),
                    ("amazon_tr", "Mechanical keyboard", 1),
                    ("gratis", "Foundation", 2),
                    ("rossmann_tr", "Moisturizer", 1),
                    ("eveshop_tr", "Foundation", 0),
                ]
                site_results = []
                for key, q, dl in site_tests:
                    res = await _run_site_query(client, sources[key], q, detail_limit=dl)
                    site_results.append(res)
                    print("SITE:", json.dumps(res, ensure_ascii=False))

                # Phase 9: Generic scraping across all 7 required product categories (zero hardcoded category allowlist)
                generic_targets = [
                    ("akakce", "Mechanical keyboard"),
                    ("akakce", "Wireless headphones"),
                    ("akakce", "Laptop"),
                    ("akakce", "Monitor"),
                    ("eveshop_tr", "Foundation"),
                    ("eveshop_tr", "Mascara"),
                    ("eveshop_tr", "Skincare moisturizer"),
                ]
                generic_results = []
                for key, q in generic_targets:
                    res = await _run_site_query(client, sources[key], q, detail_limit=0, force_generic=True)
                    generic_results.append(res)
                    print("GENERIC:", json.dumps(res, ensure_ascii=False))

                # Filter discovery & separation test on live Amazon Türkiye
                filter_brief = extract_demo_brief("I want a black wireless gaming keyboard with mechanical switches, preferably Logitech")
                filter_plan = plan_discovery(filter_brief, [sources["amazon_tr"]])
                filter_step = filter_plan.steps[0].model_copy(update={"detail_limit": 0})
                amz_adp = get_adapter("amazon_tr")
                assert amz_adp is not None
                f_raw, f_notes = await amz_adp.discover(client, sources["amazon_tr"], filter_step, RequestBudget(4))
                filter_check = {
                    "input": "I want a black wireless gaming keyboard with mechanical switches, preferably Logitech",
                    "detected_category": filter_brief.category,
                    "initial_search_query": filter_step.queries[0] if filter_step.queries else None,
                    "requirements": [{"name": r.name, "value": r.value, "required": r.required} for r in filter_brief.requirements],
                    "products_extracted": len(f_raw),
                    "notes": f_notes,
                }
                print("FILTER:", json.dumps(filter_check, ensure_ascii=False))

                return {"site_tests": site_results, "generic_tests": generic_results, "filter_check": filter_check}
            finally:
                await client.aclose()
        finally:
            rstore.engine.dispose()


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    asyncio.run(run_diagnostics())


if __name__ == "__main__":
    main()
