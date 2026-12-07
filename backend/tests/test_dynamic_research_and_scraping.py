"""Comprehensive unit and end-to-end verification tests for:
1. Open-ended dynamic bilingual product category detection.
2. Persistent multi-turn conversation context without category/feature loss.
3. General Web Scraping strategy (search form discovery + clean query + no filters).
4. Site-Specific Web Scraping strategy (clean query + dynamic filter discovery + no silent fallback).
5. Unsupported filters preserved without fabrication and evaluated against scraped detail specs.
6. Exclusive single AI vs offline response handling.
"""

from __future__ import annotations

import json
import tempfile
import time
import unittest
from pathlib import Path

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from decimate_api.local_accounts import LocalAccounts, local_account_router
from decimate_api.main import create_app
from decimate_api.model_connection.gateway import ModelGateway
from decimate_api.model_connection.routes import agent_model_router
from decimate_api.model_connection.sessions import ModelSessions
from decimate_api.research_adapters import DemoBriefInterpreter, FixtureCatalog, detect_product_category
from decimate_api.research_models import Brief, Requirement
from decimate_api.research_routes import research_router
from decimate_api.research_store import ResearchStore
from decimate_api.scraping.adapters import get_adapter
from decimate_api.scraping.adapters.base import SourceConfigRecord
from decimate_api.scraping.filters import discover_page_filters, discover_search_form, match_and_apply_filters
from decimate_api.scraping.http import HostRateLimiter, RequestBudget, RobotsDisallowedError, ScrapingHttpClient
from decimate_api.scraping.planner import build_product_search_queries, plan_discovery


def _make_product_ld(name: str, price: int, url: str, seller: str = "KeyboardShop", brand: str = "KeyBrand") -> dict:
    return {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": name,
        "brand": {"@type": "Brand", "name": brand},
        "offers": {
            "@type": "Offer",
            "price": price,
            "priceCurrency": "TRY",
            "seller": {"@type": "Organization", "name": seller},
        },
        "url": url,
    }


def _general_store_handler(seen_urls: list[str]):
    def handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        path = request.url.path
        if path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /\n")
        if path == "/":
            return httpx.Response(
                200,
                text="""
                <html><body>
                  <form role="search" action="/arama" method="get">
                    <input type="search" name="q" placeholder="Search products..." />
                  </form>
                </body></html>
                """,
                headers={"content-type": "text/html"},
            )
        if path == "/arama":
            ld = {
                "@context": "https://schema.org",
                "@type": "ItemList",
                "itemListElement": [
                    {
                        "@type": "ListItem",
                        "position": 1,
                        "url": "https://generalstore.example.test/p/k8-pro",
                        "item": _make_product_ld(
                            "KeyBrand K8 Pro Mechanical Keyboard",
                            2890,
                            "https://generalstore.example.test/p/k8-pro",
                        ),
                    }
                ],
            }
            return httpx.Response(
                200,
                text=f"""
                <html>
                  <head><script type="application/ld+json">{json.dumps(ld)}</script></head>
                  <body>
                    <aside class="filters">
                      <fieldset><legend>Connectivity</legend>
                        <label><input type="checkbox" name="conn" value="wireless"> Wireless</label>
                      </fieldset>
                    </aside>
                  </body>
                </html>
                """,
                headers={"content-type": "text/html"},
            )
        if path == "/p/k8-pro":
            ld = _make_product_ld(
                "KeyBrand K8 Pro Mechanical Keyboard",
                2890,
                "https://generalstore.example.test/p/k8-pro",
            )
            return httpx.Response(
                200,
                text=f"""
                <html>
                  <head><script type="application/ld+json">{json.dumps(ld)}</script></head>
                  <body>
                    <table>
                      <tr><th>Switch Type</th><td>Red</td></tr>
                      <tr><th>Connectivity</th><td>Wireless</td></tr>
                    </table>
                  </body>
                </html>
                """,
                headers={"content-type": "text/html"},
            )
        return httpx.Response(404)

    return handler


def _site_specific_store_handler(seen_urls: list[str], *, disallow_max_price: bool = False):
    def handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        path = request.url.path
        params = dict(request.url.params)
        if path == "/robots.txt":
            robots = "User-agent: *\nAllow: /\n"
            if disallow_max_price:
                robots += "Disallow: /*max_price=\n"
            return httpx.Response(200, text=robots)
        if path == "/":
            return httpx.Response(
                200,
                text="""
                <html><body>
                  <form action="/find" method="get">
                    <input type="text" name="term" aria-label="Search store" />
                  </form>
                </body></html>
                """,
                headers={"content-type": "text/html"},
            )
        if path == "/find":
            if params.get("conn") == "wireless" and params.get("max_price") == "3000":
                items = [
                    {
                        "@type": "ListItem",
                        "position": 1,
                        "url": "https://filterstore.example.test/kb/alpha-wireless",
                        "item": _make_product_ld(
                            "Alpha K2 Wireless Mechanical Keyboard",
                            2650,
                            "https://filterstore.example.test/kb/alpha-wireless",
                            brand="Alpha",
                        ),
                    },
                    {
                        "@type": "ListItem",
                        "position": 2,
                        "url": "https://filterstore.example.test/kb/beta-soldered",
                        "item": _make_product_ld(
                            "Beta Soldered Wireless Mechanical Keyboard",
                            2450,
                            "https://filterstore.example.test/kb/beta-soldered",
                            brand="Beta",
                        ),
                    },
                    {
                        "@type": "ListItem",
                        "position": 3,
                        "url": "https://filterstore.example.test/kb/gamma-unknown",
                        "item": _make_product_ld(
                            "Gamma Compact Wireless Mechanical Keyboard",
                            2800,
                            "https://filterstore.example.test/kb/gamma-unknown",
                            brand="Gamma",
                        ),
                    },
                ]
            else:
                # Unfiltered search returns non-matching expensive wired item + others
                items = [
                    {
                        "@type": "ListItem",
                        "position": 1,
                        "url": "https://filterstore.example.test/kb/wired-expensive",
                        "item": _make_product_ld(
                            "MegaWired Mechanical Keyboard",
                            5200,
                            "https://filterstore.example.test/kb/wired-expensive",
                            brand="Mega",
                        ),
                    }
                ]
            ld = {"@context": "https://schema.org", "@type": "ItemList", "itemListElement": items}
            return httpx.Response(
                200,
                text=f"""
                <html>
                  <head><script type="application/ld+json">{json.dumps(ld)}</script></head>
                  <body>
                    <aside id="filters">
                      <form action="/find" method="get">
                        <fieldset>
                          <legend>Connectivity</legend>
                          <label><input type="checkbox" name="conn" value="wireless"> Wireless</label>
                          <label><input type="checkbox" name="conn" value="wired"> Wired</label>
                        </fieldset>
                        <fieldset>
                          <legend>Switch Type</legend>
                          <select name="switch_type">
                            <option value="red">Red</option>
                            <option value="brown">Brown</option>
                          </select>
                        </fieldset>
                        <fieldset>
                          <legend>Price Range</legend>
                          <input type="number" name="min_price" min="0" placeholder="Min TL" />
                          <input type="number" name="max_price" max="20000" placeholder="Max TL" />
                        </fieldset>
                      </form>
                    </aside>
                  </body>
                </html>
                """,
                headers={"content-type": "text/html"},
            )
        if path == "/kb/alpha-wireless":
            ld = _make_product_ld(
                "Alpha K2 Wireless Mechanical Keyboard",
                2650,
                "https://filterstore.example.test/kb/alpha-wireless",
                brand="Alpha",
            )
            return httpx.Response(
                200,
                text=f"""
                <html>
                  <head><script type="application/ld+json">{json.dumps(ld)}</script></head>
                  <body>
                    <table>
                      <tr><th>Connectivity</th><td>Wireless</td></tr>
                      <tr><th>Hot-swappable</th><td>Yes</td></tr>
                      <tr><th>Switch Type</th><td>Red</td></tr>
                    </table>
                  </body>
                </html>
                """,
                headers={"content-type": "text/html"},
            )
        if path == "/kb/beta-soldered":
            ld = _make_product_ld(
                "Beta Soldered Wireless Mechanical Keyboard",
                2450,
                "https://filterstore.example.test/kb/beta-soldered",
                brand="Beta",
            )
            return httpx.Response(
                200,
                text=f"""
                <html>
                  <head><script type="application/ld+json">{json.dumps(ld)}</script></head>
                  <body>
                    <table>
                      <tr><th>Connectivity</th><td>Wireless</td></tr>
                      <tr><th>Hot-swappable</th><td>No</td></tr>
                      <tr><th>Switch Type</th><td>Brown</td></tr>
                    </table>
                  </body>
                </html>
                """,
                headers={"content-type": "text/html"},
            )
        if path == "/kb/gamma-unknown":
            ld = _make_product_ld(
                "Gamma Compact Wireless Mechanical Keyboard",
                2800,
                "https://filterstore.example.test/kb/gamma-unknown",
                brand="Gamma",
            )
            return httpx.Response(
                200,
                text=f"""
                <html>
                  <head><script type="application/ld+json">{json.dumps(ld)}</script></head>
                  <body>
                    <table>
                      <tr><th>Connectivity</th><td>Wireless</td></tr>
                    </table>
                  </body>
                </html>
                """,
                headers={"content-type": "text/html"},
            )
        return httpx.Response(404)

    return handler


class DynamicCategoryAndChatTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.database = Path(directory) / "research.sqlite3"
        self.sessions = ModelSessions(ttl_seconds=60)
        self.accounts = LocalAccounts(self.database.with_suffix(".accounts.sqlite3"))
        self.accounts.start()
        self.store = ResearchStore(self.database)
        self.store.start()
        self.addCleanup(self.store.close)
        self.model_queue: list[str] = []
        self.model_calls: list[dict] = []

        app = FastAPI()
        app.include_router(local_account_router(self.accounts, self.sessions.disconnect_owner))
        app.include_router(research_router(self.store, DemoBriefInterpreter(), FixtureCatalog(), self.accounts))
        app.include_router(
            agent_model_router(
                self.store,
                self.accounts,
                gateway=ModelGateway(local_transport=httpx.MockTransport(self._local_model)),
                sessions=self.sessions,
            )
        )
        self.client = self.enterContext(TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 50000)))

    def _local_model(self, request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content) if request.content else {}
        self.model_calls.append(payload)
        if request.method == "GET" and request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "test-model"}]})
        reply = self.model_queue.pop(0) if self.model_queue else json.dumps({"intent": "advice", "response": "Ready."})
        return httpx.Response(200, json={"choices": [{"message": {"content": reply}}]})

    def test_scenario_1_arbitrary_bilingual_product_categories_supported(self) -> None:
        cases = (
            ("I want a mechanical keyboard.", "mechanical keyboard"),
            ("I am looking for a wireless mouse.", "wireless mouse"),
            ("I need a monitor.", "monitor"),
            ("Looking for a coffee machine.", "coffee machine"),
            ("I want a camera.", "camera"),
            ("Need headphones.", "headphones"),
            ("I want a smartphone.", "smartphone"),
            ("Looking for an office chair.", "office chair"),
            ("Kahve makinesi arıyorum.", "kahve makinesi"),
            ("Mekanik klavye arıyorum.", "mekanik klavye"),
        )
        for text, expected in cases:
            with self.subTest(request=text):
                self.assertEqual(detect_product_category(text), expected)
                res = self.client.post("/api/research", json={"request": text})
                self.assertEqual(res.status_code, 201, res.text)
                body = res.json()
                self.assertEqual(body["brief"]["category"], expected)
                self.assertNotEqual(body["needs_field"], "category")
                if body["follow_up"]:
                    self.assertNotIn("What kind of product", body["follow_up"])

    def test_scenario_2_multi_turn_offline_retains_category_budget_and_features(self) -> None:
        draft = self.client.post("/api/research", json={"request": "I am looking for a mechanical keyboard."}).json()
        url = f"/api/research/{draft['id']}"
        self.assertEqual(draft["brief"]["category"], "mechanical keyboard")
        self.assertEqual(draft["needs_field"], "budget")

        t1 = self.client.post(f"{url}/needs-reply", json={"turn_count": 0, "answer": "Around 3000 TL."})
        self.assertEqual(t1.status_code, 200, t1.text)
        b1 = t1.json()
        self.assertEqual(b1["brief"]["category"], "mechanical keyboard")
        self.assertIsNone(b1["follow_up"])
        self.assertTrue(any("3,000 TL" in p for p in b1["brief"]["preferences"]))

        # Edit brief with wireless requirement OR confirm and revise in chat without losing category or budget
        confirmed = self.client.put(f"{url}/brief", json=b1["brief"]).json()
        t2 = self.client.post(f"{url}/needs-reply", json={"turn_count": 1, "brief_version": confirmed["brief_version"], "answer": "Wireless"})
        self.assertEqual(t2.status_code, 200, t2.text)
        b2 = t2.json()
        self.assertEqual(b2["brief"]["category"], "mechanical keyboard")
        self.assertTrue(any("3,000 TL" in p for p in b2["brief"]["preferences"]))
        reqs = {r["name"]: r["value"] for r in b2["brief"]["requirements"]}
        self.assertEqual(reqs.get("Connectivity"), "Wireless")

    def test_scenario_6_exclusive_ai_vs_offline_single_response_multi_turn(self) -> None:
        # Connect local AI model
        conn = self.client.post(
            "/api/agent-model/session",
            json={"mode": "local", "base_url": "http://localhost:8001/v1", "model": "test-model"},
        )
        self.assertEqual(conn.status_code, 200, conn.text)

        self.model_queue = [
            json.dumps({
                "brief": {"category": "mechanical keyboard"},
                "follow_up": "What budget do you have in mind, and do you prefer wired or wireless?",
            }),
            json.dumps({
                "intent": "update",
                "brief": {"budget_try": 3000},
                "response": "Got it — up to 3,000 TL for a mechanical keyboard. Do you prefer wireless or wired?",
            }),
            json.dumps({
                "intent": "update",
                "brief": {"requirements": [{"name": "Connectivity", "value": "Wireless", "required": True}]},
                "response": "Added wireless connectivity to your 3,000 TL mechanical keyboard brief. Ready when you confirm.",
            }),
        ]

        r1 = self.client.post("/api/agent-model/research", json={"request": "I am looking for a mechanical keyboard."})
        self.assertEqual(r1.status_code, 201, r1.text)
        d1 = r1.json()
        self.assertEqual(d1["brief"]["category"], "mechanical keyboard")
        self.assertEqual(d1["follow_up"], "What budget do you have in mind, and do you prefer wired or wireless?")
        self.assertEqual(len(d1["needs_turns"]), 0)

        r2 = self.client.post(f"/api/agent-model/research/{d1['id']}/needs-reply", json={"turn_count": 0, "answer": "Around 3000 TL."})
        self.assertEqual(r2.status_code, 200, r2.text)
        d2 = r2.json()
        self.assertEqual(d2["brief"]["category"], "mechanical keyboard")
        self.assertEqual(d2["brief"]["budget_try"], 3000)
        # Strictly 1 AI response, ZERO offline follow_up duplicate
        self.assertEqual(d2["needs_turns"][-1]["response"], "Got it — up to 3,000 TL for a mechanical keyboard. Do you prefer wireless or wired?")
        self.assertIsNone(d2["follow_up"])

        r3 = self.client.post(f"/api/agent-model/research/{d1['id']}/needs-reply", json={"turn_count": 1, "answer": "Wireless"})
        self.assertEqual(r3.status_code, 200, r3.text)
        d3 = r3.json()
        self.assertEqual(d3["brief"]["category"], "mechanical keyboard")
        self.assertEqual(d3["brief"]["budget_try"], 3000)
        self.assertEqual({req["name"]: req["value"] for req in d3["brief"]["requirements"]}, {"Connectivity": "Wireless"})
        self.assertEqual(d3["needs_turns"][-1]["response"], "Added wireless connectivity to your 3,000 TL mechanical keyboard brief. Ready when you confirm.")
        self.assertIsNone(d3["follow_up"])

        # Disconnect AI -> offline mode sends only offline question
        self.client.delete("/api/agent-model/session")
        off = self.client.post("/api/research", json={"request": "I am looking for a coffee machine."}).json()
        self.assertEqual(off["mode"], "demo")
        self.assertEqual(off["brief"]["category"], "coffee machine")
        self.assertEqual(off["follow_up"], "What is the most you want to spend in TL?")


class ScrapingStrategyAndEvaluationTests(unittest.IsolatedAsyncioTestCase):
    async def test_scenario_3_general_scraping_searches_clean_product_without_filter_interaction(self) -> None:
        seen_urls: list[str] = []
        transport = httpx.MockTransport(_general_store_handler(seen_urls))
        client = ScrapingHttpClient(limiter=HostRateLimiter(), transport=transport, sleep=lambda _: None)

        brief = Brief(
            category="mechanical keyboard",
            budget_try=3000,
            requirements=[Requirement(name="Connectivity", value="Wireless", required=True)],
        )
        queries = build_product_search_queries(brief)
        self.assertEqual(queries, ["mechanical keyboard", "mekanik klavye"])
        self.assertFalse(any("wireless" in q.lower() or "3000" in q for q in queries))

        src = SourceConfigRecord(
            id="g1",
            key="generalstore",
            name="General Store",
            base_url="https://generalstore.example.test",
            adapter="generic",
            scraping_strategy="general",
            categories=["*"],
        )
        plan = plan_discovery(brief, [src])
        self.assertEqual(len(plan.steps), 1)
        step = plan.steps[0]
        self.assertEqual(step.scraping_strategy, "general")
        self.assertEqual(step.filters, {})

        adapter = get_adapter(step.adapter)
        assert adapter is not None
        listings, notes = await adapter.discover(client, src, step, RequestBudget(5))
        self.assertEqual(len(listings), 1)
        self.assertEqual(listings[0].name, "KeyBrand K8 Pro Mechanical Keyboard")
        # Strictly NO website-specific filter params applied in general mode
        self.assertTrue(all("conn=" not in u and "max_price=" not in u for u in seen_urls), seen_urls)
        self.assertIn("strategy:general", notes)

    async def test_scenario_4_site_specific_dynamic_filters_and_no_silent_fallback(self) -> None:
        seen_urls: list[str] = []
        transport = httpx.MockTransport(_site_specific_store_handler(seen_urls))
        client = ScrapingHttpClient(limiter=HostRateLimiter(), transport=transport, sleep=lambda _: None)

        brief = Brief(
            category="mechanical keyboard",
            budget_try=3000,
            requirements=[Requirement(name="Connectivity", value="Wireless", required=True)],
        )
        src = SourceConfigRecord(
            id="ss1",
            key="filterstore",
            name="Filter Store",
            base_url="https://filterstore.example.test",
            adapter="generic",
            scraping_strategy="site_specific",
            categories=["*"],
        )
        plan = plan_discovery(brief, [src])
        self.assertEqual(len(plan.steps), 1)
        step = plan.steps[0]
        self.assertEqual(step.scraping_strategy, "site_specific")
        self.assertEqual(step.adapter, "site_specific")
        self.assertEqual(step.queries, ["mechanical keyboard"])

        adapter = get_adapter(step.adapter)
        assert adapter is not None
        listings, notes = await adapter.discover(client, src, step, RequestBudget(8))
        # Search step used clean query ONLY; filter step applied discovered conn=wireless & max_price=3000
        self.assertIn("https://filterstore.example.test/find?term=mechanical+keyboard", seen_urls)
        filtered_reqs = [u for u in seen_urls if "conn=wireless" in u and "max_price=3000" in u]
        self.assertTrue(filtered_reqs, seen_urls)
        self.assertTrue(any(n.startswith("applied_filter:") for n in notes), notes)
        self.assertEqual(len(listings), 3)

        # No silent fallback if filtered URL is disallowed by robots.txt
        blocked_urls: list[str] = []
        blocked_client = ScrapingHttpClient(
            limiter=HostRateLimiter(),
            transport=httpx.MockTransport(_site_specific_store_handler(blocked_urls, disallow_max_price=True)),
            sleep=lambda _: None,
        )
        with self.assertRaises(RobotsDisallowedError):
            await adapter.discover(blocked_client, src, step, RequestBudget(8))

    def test_scenario_4_filter_discovery_handles_forms_and_controls_dynamically(self) -> None:
        html = """
        <form action="/catalog-search"><input type="search" name="kw" /></form>
        <div class="filters">
          <fieldset><legend>Switch</legend>
            <label><input type="checkbox" name="sw" value="red"> Red</label>
          </fieldset>
          <select name="layout"><option value="tkl">TKL</option></select>
          <input type="range" name="budget_slider" min="500" max="10000" />
          <div class="facet"><a href="/catalog-search?kw=keyboard&amp;rgb=1">RGB Backlit</a></div>
        </div>
        """
        form = discover_search_form(html, "https://shop.example/home")
        self.assertIsNotNone(form)
        assert form is not None
        self.assertEqual(form[0], "https://shop.example/catalog-search")
        self.assertEqual(form[1], "kw")

        groups = discover_page_filters(html, "https://shop.example/catalog-search?kw=keyboard")
        types = {g.control_type for g in groups}
        self.assertTrue({"checkbox", "dropdown", "slider", "link_facet"}.issubset(types), types)


class EndToEndUnsupportedFilterAndEvaluationTests(unittest.TestCase):
    def test_scenario_5_unsupported_filter_preserved_and_evaluated_downstream(self) -> None:
        seen_urls: list[str] = []
        transport = httpx.MockTransport(_site_specific_store_handler(seen_urls))

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "decimate.sqlite3"
            app = create_app(
                db_path,
                http_client_factory=lambda: ScrapingHttpClient(
                    limiter=HostRateLimiter(), transport=transport, sleep=lambda _: None
                ),
            )
            origin = "http://localhost:5173"
            with TestClient(app, base_url=origin, client=("127.0.0.1", 50001)) as customer, TestClient(
                app, base_url=origin, client=("127.0.0.1", 50000)
            ) as admin:
                accounts = LocalAccounts(db_path.with_suffix(".accounts.sqlite3"))

                customer.post("/api/account/register", json={"username": "kbshopper", "password": "shopper-password-123"})
                code = accounts.prepare_admin_setup("kbadmin")
                admin.post(
                    "/api/account/admin-setup",
                    json={"username": "kbadmin", "password": "admin-password-123", "code": code},
                )

                # Disable default sources so only our site_specific filterstore runs cleanly
                for src in admin.get("/api/admin/scraping/sources").json()["sources"]:
                    admin.patch(f"/api/admin/scraping/sources/{src['id']}", json={"enabled": False})

                created = admin.post(
                    "/api/admin/scraping/sources",
                    json={
                        "key": "filterstore",
                        "name": "Filter Store",
                        "base_url": "https://filterstore.example.test",
                        "adapter": "site_specific",
                        "scraping_strategy": "site_specific",
                        "categories": ["*"],
                        "enabled": True,
                    },
                )
                self.assertEqual(created.status_code, 201, created.text)

                # User requests Wireless, Hot-swappable (NOT supported as a site filter!), and optional Color Black
                draft = customer.post(
                    "/api/research",
                    json={"request": "Mechanical keyboard under 3000 TL, Wireless, Hot-swappable: Yes"},
                ).json()
                rid = draft["id"]
                brief = {
                    "category": "mechanical keyboard",
                    "min_budget_try": None,
                    "budget_try": 3000,
                    "min_screen_inches": None,
                    "preferences": [],
                    "use_cases": [],
                    "requirements": [
                        {"name": "Connectivity", "value": "Wireless", "required": True, "comparison": "match"},
                        {"name": "Hot-swappable", "value": "Yes", "required": True, "comparison": "match"},
                        {"name": "Color", "value": "Black", "required": False, "comparison": "match"},
                    ],
                }
                self.assertEqual(customer.put(f"/api/research/{rid}/brief", json=brief).status_code, 200)

                start = customer.post(f"/api/research/{rid}/discover")
                self.assertEqual(start.status_code, 202, start.text)

                deadline = time.monotonic() + 8.0
                final_state = None
                while time.monotonic() < deadline:
                    poll = customer.get(f"/api/research/{rid}/discovery").json()
                    if poll["job"] and poll["job"]["status"] != "running":
                        final_state = poll["research"]
                        break
                    time.sleep(0.05)
                self.assertIsNotNone(final_state)
                assert final_state is not None

                # Never fabricated a fake hot_swappable query parameter in HTTP URLs
                self.assertTrue(all("hot" not in u.lower() for u in seen_urls), seen_urls)

                # Admin scrape run explicitly logs applied vs unsupported filters
                runs = admin.get(f"/api/admin/scraping/executions?research_id={rid}").json()["runs"]
                self.assertEqual(len(runs), 1)
                detail = runs[0]["detail"]
                self.assertEqual(detail["scraping_strategy"], "site_specific")
                self.assertIn("Hot-swappable: Yes", detail["unsupported_filters"])
                self.assertIn("Color: Black", detail["unsupported_filters"])

                # Downstream evaluation checked Hot-swappable & optional Color against detail specs without discarding missing optional attrs
                by_name = {c["name"]: c for c in final_state["candidates"]}
                self.assertEqual(by_name["Alpha K2 Wireless Mechanical Keyboard"]["status"], "active")
                self.assertEqual(by_name["Beta Soldered Wireless Mechanical Keyboard"]["status"], "eliminated")
                self.assertEqual(by_name["Gamma Compact Wireless Mechanical Keyboard"]["status"], "pending")

                # Comparison endpoint builds dynamic rows for custom category specs
                comp = customer.get(f"/api/research/{rid}/comparison").json()
                row_keys = {row["key"] for row in comp["rows"]}
                self.assertTrue({"price_try", "seller", "connectivity", "hot_swappable", "switch_type"}.issubset(row_keys), row_keys)


if __name__ == "__main__":
    unittest.main()
