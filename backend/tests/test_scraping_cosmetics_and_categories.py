"""Comprehensive tests for category-independent research, query/filter separation,
generic search discovery, all 5 cosmetics adapters, Amazon Türkiye public HTML mode,
robots.txt WAF classification, cosmetics normalization, and multi-site failure isolation."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import httpx

from decimate_api.compatibility import assess_compatibility
from decimate_api.decisions import complete_research
from decimate_api.needs_analysis import initialize_needs, pending_field, record_reply
from decimate_api.research_adapters import detect_product_category, extract_demo_brief
from decimate_api.research_models import Brief, Candidate, NeedsAnswer, Requirement, Research
from decimate_api.research_store import ResearchStore
from decimate_api.scraping.adapters import get_adapter, list_adapters
from decimate_api.scraping.adapters.base import SourceConfigRecord
from decimate_api.scraping.attributes import canonical_attribute_key, extract_structured_text_specs
from decimate_api.scraping.engine import DiscoveryCoordinator, _candidate_to_domain
from decimate_api.scraping.filters import apply_discovered_filters, discover_page_filters, discover_search_endpoint
from decimate_api.scraping.http import AccessRestrictedError, HostRateLimiter, RequestBudget, ScrapingHttpClient
from decimate_api.scraping.models import RawOffer, RawProductListing
from decimate_api.scraping.normalize import normalize_listing
from decimate_api.scraping.planner import build_category_queries, plan_discovery
from decimate_api.scraping.registry import DEFAULT_SOURCES, ScrapingStore


class CategoryIndependenceAndFilterSeparationTests(unittest.TestCase):
    def test_seven_required_queries_and_arbitrary_categories(self) -> None:
        cases = [
            ("Mechanical keyboard", "mechanical keyboard"),
            ("Wireless headphones", "headphones"),
            ("Laptop", "laptop"),
            ("Monitor", "monitor"),
            ("Foundation", "foundation"),
            ("Mascara", "mascara"),
            ("Skincare moisturizer", "skincare moisturizer"),
            ("Coffee machine", "coffee machine"),
            ("yağlı ciltler için mat fondöten arıyorum", "fondöten"),
            ("I want a mechanical keyboard", "mechanical keyboard"),
        ]
        for query, expected in cases:
            self.assertEqual(detect_product_category(query), expected, msg=query)

    def test_multi_turn_preserves_category_and_separates_filters(self) -> None:
        state = Research(
            request="I want a mechanical keyboard",
            brief=extract_demo_brief("I want a mechanical keyboard"),
        )
        initialize_needs(state)
        self.assertEqual(state.brief.category, "mechanical keyboard")
        self.assertEqual(state.needs_field, "budget")

        payload1 = NeedsAnswer(turn_count=0, answer="Around 3000 TL")
        f1 = pending_field(state, payload1)
        record_reply(state, payload1, f1, extract_demo_brief("Around 3000 TL", budget_reply=True))
        self.assertEqual(state.brief.category, "mechanical keyboard")
        self.assertIsNone(state.follow_up)

        payload2 = NeedsAnswer(turn_count=1, answer="Wireless")
        record_reply(state, payload2, "revision", extract_demo_brief("Wireless"))
        self.assertEqual(state.brief.category, "mechanical keyboard")
        self.assertTrue(any(r.name == "Connectivity" and r.value == "Wireless" for r in state.brief.requirements))

    def test_filter_modifiers_never_mixed_into_initial_search_query(self) -> None:
        req = "I want a black wireless gaming keyboard with mechanical switches, preferably Logitech"
        brief = extract_demo_brief(req)
        self.assertEqual(brief.category, "gaming keyboard")
        queries = build_category_queries(brief)
        joined = " ".join(queries).casefold()
        for forbidden in ("black", "wireless", "logitech", "3000", "tl altı"):
            self.assertNotIn(forbidden, joined)
        req_pairs = {(r.name, r.value, r.required) for r in brief.requirements}
        self.assertIn(("Color", "black", False), req_pairs)
        self.assertIn(("Connectivity", "Wireless", True), req_pairs)
        self.assertIn(("Switch type", "Mechanical", True), req_pairs)
        self.assertIn(("Brand", "Logitech", False), req_pairs)

    def test_dynamic_search_and_filter_discovery(self) -> None:
        hp_jsonld = (
            '<script type="application/ld+json">'
            '{"@context":"https://schema.org","@type":"WebSite",'
            '"potentialAction":{"@type":"SearchAction","target":"https://shop.test/find?term={search_term_string}"}}'
            '</script>'
        )
        self.assertEqual(discover_search_endpoint(hp_jsonld, "https://shop.test"), "https://shop.test/find?term={query}")

        hp_form = '<form role="search" action="/catalog/search"><input type="search" name="q" placeholder="Ürün ara"/></form>'
        self.assertEqual(discover_search_endpoint(hp_form, "https://shop.test"), "https://shop.test/catalog/search?q={query}")

        results_html = (
            '<div id="s-refinements">'
            '<h3>Marka</h3>'
            '<a href="/s?k=gaming+keyboard&rh=p_123%3Alogitech">Logitech</a>'
            '<h3>Bağlantı</h3>'
            '<a href="/s?k=gaming+keyboard&rh=p_99%3Awireless">Kablosuz</a>'
            '<input type="number" name="low-price" />'
            '<input type="number" name="high-price" />'
            '</div>'
        )
        groups = discover_page_filters(results_html, "https://www.amazon.com.tr/s?k=gaming+keyboard")
        applied = apply_discovered_filters(
            {
                "budget_try": 3000,
                "requirements": [
                    {"name": "Brand", "value": "Logitech"},
                    {"name": "Connectivity", "value": "Wireless"},
                    {"name": "Switch type", "value": "Optical"},
                ],
            },
            groups,
            "https://www.amazon.com.tr/s?k=gaming+keyboard",
        )
        assert applied.filtered_url is not None
        self.assertIn("high-price=3000", applied.filtered_url)
        self.assertIn("Brand=Logitech", applied.applied_filters)
        self.assertIn("Connectivity=Wireless", applied.applied_filters)
        self.assertIn("Switch type=Optical", applied.unsupported_filters)


class CosmeticsNormalizationAndEvaluationTests(unittest.TestCase):
    def test_cosmetics_canonical_attributes_and_missing_stays_pending(self) -> None:
        self.assertEqual(canonical_attribute_key("Kapatıcılık"), "coverage")
        self.assertEqual(canonical_attribute_key("Bitiş"), "finish")
        self.assertEqual(canonical_attribute_key("Cilt Tipi"), "skin_type")
        self.assertEqual(canonical_attribute_key("Renk Tonu"), "shade")
        self.assertEqual(canonical_attribute_key("Hacim"), "volume")
        self.assertEqual(canonical_attribute_key("İçindekiler"), "ingredients")

        extracted = dict(extract_structured_text_specs(
            "Maybelline Fit Me Matte Fondöten No: 120 Classic Ivory 30 ml",
            "Natural matte finish, medium coverage, oily skin, SPF 18, Hyaluronic acid içerir.",
        ))
        self.assertEqual(extracted["Finish"], "Natural matte")
        self.assertEqual(extracted["Coverage"], "Medium")
        self.assertEqual(extracted["Skin type"], "Oily")
        self.assertEqual(extracted["Volume / weight"], "30 ml")
        self.assertEqual(extracted["SPF"], "18 SPF")
        self.assertIn("Hyaluronic acid", extracted["Ingredients"])

        raw = RawProductListing(
            source_key="eveshop_tr",
            source_name="Eve Shop",
            name="Test Foundation 30 ml",
            url="https://www.eveshop.com.tr/products/test-foundation",
            page_url="https://www.eveshop.com.tr/search/suggest.json?q=fondoten",
            brand="TestBrand",
            availability="InStock",
            variants=["110 Ivory", "120 Beige"],
            offers=[RawOffer(price=300.0, original_price=400.0, currency="TRY", seller="Eve Shop")],
            retrieved_at=datetime.now(UTC),
        )
        norm = normalize_listing(raw, "src-eve")
        self.assertEqual(norm.offers[0].discount_pct, 25.0)
        cand: Candidate = _candidate_to_domain(norm)
        self.assertEqual(cand.original_price_try, 400.0)
        self.assertEqual(cand.discount_pct, 25.0)
        self.assertEqual(cand.variants, ["110 Ivory", "120 Beige"])
        self.assertEqual(cand.availability, "InStock")

        # Missing required finish must produce pending, NEVER incompatible/excluded!
        brief = Brief(
            category="foundation",
            budget_try=500,
            requirements=[Requirement(name="Finish", value="Matte", required=True)],
        )
        assessment = assess_compatibility(brief, cand)
        self.assertEqual(assessment.status, "pending")


class AdaptersAndIsolationTests(unittest.IsolatedAsyncioTestCase):
    async def test_all_eight_default_sources_registered(self) -> None:
        adapter_keys = {m.key for m in list_adapters()}
        for expected in ("akakce", "cimri", "amazon_tr", "gratis", "watsons_tr", "rossmann_tr", "sephora_tr", "eveshop_tr", "generic"):
            self.assertIn(expected, adapter_keys)
        default_keys = {s["key"] for s in DEFAULT_SOURCES}
        self.assertEqual(
            default_keys,
            {"akakce", "cimri", "amazon_tr", "gratis", "watsons_tr", "rossmann_tr", "sephora_tr", "eveshop_tr"},
        )

    async def test_robots_403_reports_access_restricted_not_robots_blocked(self) -> None:
        def handler(req: httpx.Request) -> httpx.Response:
            return httpx.Response(403, text="<title>Access Denied</title>errors.edgesuite.net")

        client = ScrapingHttpClient(transport=httpx.MockTransport(handler), sleep=lambda _: None)
        with self.assertRaises(AccessRestrictedError) as caught:
            await client.get("https://www.watsons.com.tr/makyaj", allowed_hosts={"www.watsons.com.tr"})
        self.assertEqual(caught.exception.status, 403)
        self.assertEqual(caught.exception.stage, "robots_check")

    async def test_cosmetics_and_amazon_html_adapters(self) -> None:
        requested_urls: list[str] = []

        def handler(req: httpx.Request) -> httpx.Response:
            url = str(req.url)
            host = req.url.host
            requested_urls.append(url)
            if req.url.path == "/robots.txt":
                if host == "www.gratis.com":
                    return httpx.Response(200, text="User-agent: *\nAllow: /\nDisallow: /search\nDisallow: *?query=*\nDisallow: *?brand=*\n")
                if host == "www.rossmann.com.tr":
                    return httpx.Response(200, text="User-agent: *\nAllow: /\nDisallow: /catalogsearch/result/*\nDisallow: *?dir*\n")
                if host in ("www.watsons.com.tr", "www.sephora.com.tr"):
                    return httpx.Response(403, text="Access Denied")
                return httpx.Response(200, text="User-agent: *\nAllow: /\n")

            if host == "www.amazon.com.tr" and req.url.path == "/s":
                if "rh=" in url:
                    return httpx.Response(
                        200,
                        text=(
                            '<div data-asin="B0LOGIKB01" data-component-type="s-search-result">'
                            '<h2><span>Logitech G915 Wireless Mechanical Keyboard</span></h2>'
                            '<a href="/logitech-g915/dp/B0LOGIKB01">Link</a>'
                            '<span data-a-strike="true"><span class="a-offscreen">3.499,00 TL</span></span>'
                            '<span class="a-offscreen">2.799,00 TL</span></div>'
                        ),
                    )
                return httpx.Response(
                    200,
                    text=(
                        '<div id="s-refinements"><h3>Marka</h3>'
                        '<a href="/s?k=gaming+keyboard&rh=p_123%3Alogitech">Logitech</a></div>'
                        '<div data-asin="B0GENKB001" data-component-type="s-search-result">'
                        '<h2><span>Generic Gaming Keyboard</span></h2>'
                        '<a href="/generic-kb/dp/B0GENKB001">Link</a>'
                        '<span class="a-offscreen">1.200,00 TL</span></div>'
                    ),
                )
            if host == "www.amazon.com.tr" and "/dp/" in req.url.path:
                return httpx.Response(
                    200,
                    text='<table><tr><th>Bağlantı</th><td>Wireless</td></tr></table><div id="availability">Stokta var</div>',
                )
            if host == "www.gratis.com" and req.url.path == "/makyaj/fondoten-c-5010304":
                return httpx.Response(
                    200,
                    text='<script type="application/ld+json">{"@type":"ItemList","itemListElement":[{"url":"https://www.gratis.com/fondoten/beaulis-fondoten-p-101"}]}</script>',
                )
            if host == "www.gratis.com" and req.url.path == "/fondoten/beaulis-fondoten-p-101":
                return httpx.Response(
                    200,
                    text=(
                        '<script type="application/ld+json">'
                        '{"@type":"Product","name":"Beaulis Mat Fondöten 30 ml","brand":{"name":"Beaulis"},'
                        '"description":"Doğal mat bitiş, orta kapatıcılık","offers":{"price":"199.00","priceCurrency":"TRY","availability":"https://schema.org/InStock"}}'
                        '</script>'
                    ),
                )
            if host == "www.rossmann.com.tr" and req.url.path == "/makyaj/fondoten":
                if "filters" in url:
                    return httpx.Response(
                        200,
                        text='<a href="/rival-de-loop-fondoten-p-st123">Rival de Loop Matte Fondöten</a><span>249,90 TL</span>',
                    )
                return httpx.Response(
                    200,
                    text=(
                        '<div id="filters"><h3>Marka</h3>'
                        '<a href="/makyaj/fondoten?filters[brand.f]=rival&dir=asc">Rival de Loop</a></div>'
                        '<a href="/rival-de-loop-fondoten-p-st123">Rival de Loop Matte Fondöten</a><span>249,90 TL</span>'
                    ),
                )
            if host == "www.rossmann.com.tr" and req.url.path == "/rival-de-loop-fondoten-p-st123":
                return httpx.Response(
                    200,
                    text='<script type="application/ld+json">{"@type":"Product","name":"Rival de Loop Matte Fondöten","brand":{"name":"Rival de Loop"},"sku":"ST123","offers":{"price":"249.90","priceCurrency":"TRY"}}</script>',
                )
            if host == "www.eveshop.com.tr" and req.url.path == "/search/suggest.json":
                return httpx.Response(
                    200,
                    json={
                        "resources": {
                            "results": {
                                "products": [
                                    {
                                        "id": 9001,
                                        "title": "Technic Soft Focus Fondöten 30 ml",
                                        "vendor": "TECHNIC",
                                        "price": "450.00",
                                        "compare_at_price_max": "600.00",
                                        "available": True,
                                        "url": "/products/technic-soft-focus?variant=1",
                                        "type": "RENKLİ KOZMETİK > YÜZ ÜRÜNLERİ",
                                        "body": "<p>Yarı mat bitiş, orta kapatıcılık, hyalüronik asit içerir.</p>",
                                        "tags": ["fondoten", "mat"],
                                    }
                                ]
                            }
                        }
                    },
                    headers={"content-type": "application/json"},
                )
            return httpx.Response(404, text="Not Found")

        client = ScrapingHttpClient(transport=httpx.MockTransport(handler), sleep=lambda _: None)

        # 1. Amazon Türkiye public HTML + dynamic #s-refinements filter
        with patch.dict(os.environ, {}, clear=False):
            for k in ("DECIMATE_AMAZON_CREATORS_CREDENTIAL_ID", "DECIMATE_AMAZON_CREATORS_CREDENTIAL_SECRET", "DECIMATE_AMAZON_PARTNER_TAG"):
                os.environ.pop(k, None)
            amz = get_adapter("amazon_tr")
            assert amz is not None
            amz_src = SourceConfigRecord(id="a", key="amazon_tr", name="Amazon Türkiye", base_url="https://www.amazon.com.tr", adapter="amazon_tr", categories=["*"])
            brief = extract_demo_brief("I want a gaming keyboard, preferably Logitech")
            step = amz.plan_step(amz_src, brief, build_category_queries(brief), 2)
            assert step is not None
            amz_items, amz_notes = await amz.discover(client, amz_src, step, RequestBudget(6))
            self.assertEqual(amz_items[0].name, "Logitech G915 Wireless Mechanical Keyboard")
            self.assertEqual(amz_items[0].offers[0].original_price, 3499.0)
            self.assertIn("applied_filter:Brand=Logitech", amz_notes)

        # 2. Gratis (never hits disallowed /search!)
        gratis = get_adapter("gratis")
        assert gratis is not None
        g_src = SourceConfigRecord(id="g", key="gratis", name="Gratis", base_url="https://www.gratis.com", adapter="gratis", categories=["*"])
        g_step = gratis.plan_step(g_src, Brief(category="foundation"), ["fondöten"], 2)
        assert g_step is not None
        g_items, _ = await gratis.discover(client, g_src, g_step, RequestBudget(6))
        self.assertEqual(g_items[0].brand, "Beaulis")
        self.assertEqual(g_items[0].offers[0].price, 199.0)
        self.assertFalse(any("gratis.com/search" in u for u in requested_urls))

        # 3. Rossmann (strips disallowed dir= param from facet URL!)
        ross = get_adapter("rossmann_tr")
        assert ross is not None
        r_src = SourceConfigRecord(id="r", key="rossmann_tr", name="Rossmann", base_url="https://www.rossmann.com.tr", adapter="rossmann_tr", categories=["*"])
        r_step = ross.plan_step(r_src, Brief(category="foundation", requirements=[Requirement(name="Brand", value="Rival")]), ["fondöten"], 2)
        assert r_step is not None
        r_items, r_notes = await ross.discover(client, r_src, r_step, RequestBudget(6))
        self.assertEqual(r_items[0].model_code, "ST123")
        self.assertIn("applied_filter:Brand=Rival", r_notes)
        self.assertFalse(any("dir=asc" in u for u in requested_urls))

        # 4. Eve Shop (Shopify predictive search JSON)
        eve = get_adapter("eveshop_tr")
        assert eve is not None
        e_src = SourceConfigRecord(id="e", key="eveshop_tr", name="Eve Shop", base_url="https://www.eveshop.com.tr", adapter="eveshop_tr", categories=["*"])
        e_step = eve.plan_step(e_src, Brief(category="foundation"), ["fondöten"], 2)
        assert e_step is not None
        e_items, _ = await eve.discover(client, e_src, e_step, RequestBudget(3))
        self.assertEqual(e_items[0].brand, "TECHNIC")
        self.assertEqual(e_items[0].offers[0].original_price, 600.0)
        self.assertEqual(e_items[0].availability, "InStock")

        # 5. Watsons & Sephora Akamai 403 -> AccessRestrictedError
        for key, base_url in (("watsons_tr", "https://www.watsons.com.tr"), ("sephora_tr", "https://www.sephora.com.tr")):
            adp = get_adapter(key)
            assert adp is not None
            src = SourceConfigRecord(id=key, key=key, name=key, base_url=base_url, adapter=key, categories=["*"])
            with self.assertRaises(AccessRestrictedError):
                await adp.test_connection(client, src, category="foundation")

    async def test_multisite_failure_isolation_in_coordinator(self) -> None:
        def handler(req: httpx.Request) -> httpx.Response:
            host = req.url.host
            if host == "www.watsons.com.tr":
                return httpx.Response(403, text="Access Denied")
            if req.url.path == "/robots.txt":
                return httpx.Response(200, text="User-agent: *\nAllow: /\n")
            if host == "www.eveshop.com.tr":
                return httpx.Response(
                    200,
                    json={"resources": {"results": {"products": [{"id": 1, "title": "Working Foundation", "vendor": "BrandX", "price": "320.00", "available": True, "url": "/products/working", "body": "Mat bitiş"}]}}},
                    headers={"content-type": "application/json"},
                )
            if host == "www.gratis.com":
                return httpx.Response(200, text="<html><body>No items</body></html>")
            return httpx.Response(404, text="Not found")

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "test.sqlite3"
            rstore = ResearchStore(db_path)
            try:
                rstore.start()
                sstore = ScrapingStore(rstore.engine)
                sstore.start()
                # Keep only watsons (403), gratis (empty), eveshop (ok) enabled
                for s in sstore.list_sources():
                    sstore.update_source(s.id, {"enabled": s.key in ("watsons_tr", "gratis", "eveshop_tr")})

                state = Research(request="Foundation under 500 TL", brief=Brief(category="foundation", budget_try=500), confirmed=True)
                rstore.create(state, "owner-1")

                coord = DiscoveryCoordinator(
                    rstore,
                    sstore,
                    http_client_factory=lambda: ScrapingHttpClient(limiter=HostRateLimiter(), transport=httpx.MockTransport(handler), sleep=lambda _: None),
                    cooldown_minutes=1,
                )
                job = await coord._execute_job(sstore.create_job(state.id, "foundation"), state.id, "owner-1", None)
                self.assertEqual(job["status"], "completed")
                updated, _ = rstore.get(state.id, "owner-1") or (None, 0)
                assert updated is not None
                self.assertEqual(len(updated.candidates), 1)
                self.assertEqual(updated.candidates[0].name, "Working Foundation")
                runs = {r["source_key"]: r["status"] for r in sstore.list_runs(research_id=state.id)}
                self.assertEqual(runs["watsons_tr"], "restricted")
                self.assertEqual(runs["gratis"], "error")
                self.assertEqual(runs["eveshop_tr"], "operational")
                eve_run = next(r for r in sstore.list_runs(research_id=state.id) if r["source_key"] == "eveshop_tr")
                self.assertGreaterEqual(len(eve_run["detail"].get("stages") or []), 7)
                self.assertEqual(eve_run["detail"].get("products_normalized"), 1)
            finally:
                rstore.engine.dispose()

    async def test_default_source_adapter_healing_and_validation(self) -> None:
        from decimate_api.scraping.diagnostics import classify_scraping_exception, validate_raw_listings
        from decimate_api.scraping.html_parse import strip_shipping_and_installment_text
        from decimate_api.scraping.registry import SourceRow
        from sqlalchemy.orm import Session

        self.assertNotIn("250 TL", strip_shipping_and_installment_text("250 TL üzeri kargo bedava"))
        self.assertNotIn("150 TL", strip_shipping_and_installment_text("3 x 150 TL taksit"))
        cls_name, _ = classify_scraping_exception(None, html_sample='<html><body><div id="root"></div></body></html>')
        self.assertEqual(cls_name, "javascript_rendering_problem")
        cls_empty, _ = classify_scraping_exception(None, html_sample="<html><body>Aradığınız ürün bulunamadı.</body></html>")
        self.assertEqual(cls_empty, "empty_search_results")

        bad = RawProductListing(
            source_key="x", source_name="X", name="Home", url="https://shop.test/",
            page_url="https://shop.test/", retrieved_at=datetime.now(UTC),
        )
        good = RawProductListing(
            source_key="x", source_name="X", name="Real Foundation 30 ml", url="https://shop.test/products/real",
            page_url="https://shop.test/", offers=[RawOffer(price=299.0)], retrieved_at=datetime.now(UTC),
        )
        valid, rejected = validate_raw_listings([bad, good])
        self.assertEqual(len(valid), 1)
        self.assertEqual(len(rejected), 1)

        with tempfile.TemporaryDirectory() as tmp:
            rstore = ResearchStore(Path(tmp) / "heal.sqlite3")
            try:
                rstore.start()
                sstore = ScrapingStore(rstore.engine)
                sstore.start()
                with Session(rstore.engine) as db:
                    for row in db.query(SourceRow).filter(SourceRow.key.in_(("amazon_tr", "sephora_tr"))).all():
                        row.adapter = "generic"
                        row.availability = "error"
                    db.commit()
                healed = {s.key: s for s in sstore.list_sources()}
                self.assertEqual(healed["amazon_tr"].adapter, "amazon_tr")
                self.assertEqual(healed["sephora_tr"].adapter, "sephora_tr")
                self.assertEqual(healed["amazon_tr"].availability, "untested")
            finally:
                rstore.engine.dispose()
