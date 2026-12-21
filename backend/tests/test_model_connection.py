import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from decimate_api.decisions import complete_research
from decimate_api.local_accounts import LocalAccounts, local_account_router
from decimate_api.main import create_app
from decimate_api.model_connection.gateway import ModelGateway
from decimate_api.model_connection.research import Source
from decimate_api.model_connection.routes import agent_model_router
from decimate_api.model_connection.sessions import COOKIE_NAME, VISION_COOKIE, ModelSessions
from decimate_api.model_connection.vision import challenge
from decimate_api.research_adapters import DemoBriefInterpreter, FixtureCatalog
from decimate_api.research_models import Brief, Candidate, Evidence, Research, SourceDocument, now
from decimate_api.research_routes import research_router
from decimate_api.research_store import ResearchStore
from decimate_api.scraping.engine import DiscoveryCoordinator
from decimate_api.scraping.http import ScrapingHttpClient
from decimate_api.scraping.registry import ScrapingStore

BASE = "/api/agent-model"
TEST_KEY = "dummy-key-never-persist"


class ModelConnectionTest(TestCase):
    def test_review_tool_retrieves_fetches_and_persists_only_selected_product(self):
        asin = "B0AMZTV055"
        url = f"https://www.amazon.com.tr/dp/{asin}"
        tv = Candidate(id="tv", name="LG TV", model_code=asin, product_url=url, evidence=[], note="",
                       average_review_rating=4.4, review_count=42)
        other = Candidate(id="other", name="Other TV", model_code="OTHER55", evidence=[], note="")
        state = Research(request="A TV", confirmed=True, researched=True, mode="model",
                         brief=Brief(category="television"), candidates=[tv, other])
        self.store.create(state)
        self.store.save(state, 1, sources=[
            (tv.id, SourceDocument(kind="rating", mode="live", model_code=asin, checked_at=now(),
                                   source_url=url, text="Average rating: 4.4/5 (42 ratings)")),
            (other.id, SourceDocument(kind="review", mode="live", model_code=other.model_code, checked_at=now(),
                                      source_url="https://shop.example/r", text="Unrelated complaint")),
        ])
        calls, pages = [], []

        def amazon(request):
            pages.append(request.url.path)
            if request.url.path == "/robots.txt":
                return httpx.Response(200, text="User-agent: *\nAllow: /")
            if "/dp/" in request.url.path:
                return httpx.Response(200, text='<span id="acrCustomerReviewText">(42)</span>')
            return httpx.Response(200, text='<li id="R123" data-hook="review">'
                                  '<span data-hook="review-body">Ekran çok parlak.</span></li>')

        async def complete(connection, system, prompt, *, max_tokens):
            data = json.loads(prompt)
            calls.append(data)
            if system.startswith("You summarize"):
                return json.dumps({"products": [{"index": 0, "overall_review_sentiment": "positive",
                                                  "review_summary": "A buyer praises screen brightness.",
                                                  "confidence": 0.9}]})
            if data["specialist_analysis_requested"]:
                hit = next(p for p in data["retrieved_sources"] if p["kind"] == "review")
                return json.dumps({"intent": "advice", "response": "Ekranı parlak bulunmuş.", "source_ids": [hit["passage_id"]]})
            return json.dumps({"intent": "reviews", "candidate_ids": ["tv", "tv", "unknown"]})

        registry = ScrapingStore(self.store.engine)
        registry.start()
        coordinator = DiscoveryCoordinator(self.store, registry, http_client_factory=lambda:
            ScrapingHttpClient(transport=httpx.MockTransport(amazon), sleep=lambda _: None))
        app = FastAPI()
        app.include_router(agent_model_router(self.store, self.accounts, gateway=SimpleNamespace(complete=complete),
                                              coordinator=coordinator, sessions=self.sessions))
        self.client.post(f"{BASE}/session", json={
            "mode": "local", "base_url": "http://localhost:8001/v1", "model": "test-model",
        })
        with TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 50000)) as client:
            client.cookies.update(self.client.cookies)
            for turn in range(2):
                response = client.post(f"{BASE}/research/{state.id}/needs-reply", json={
                    "turn_count": turn, "answer": f"{asin} kullanıcı yorumlarını özetle",
                })
                self.assertEqual(response.status_code, 200, response.text)
                self.assertIn("#R123", response.json()["needs_turns"][-1]["response"])
        self.assertEqual(pages, ["/robots.txt", f"/dp/{asin}", f"/product-reviews/{asin}"])
        self.assertEqual(calls[0]["retrieved_sources"][0]["kind"], "rating")
        self.assertEqual(calls[1]["products"][0]["reviews"][0]["text"], "Ekran çok parlak.")
        self.assertNotIn("Unrelated complaint", str(calls))
        saved = self.store.get(state.id)[0]
        self.assertIn("screen brightness", saved.candidates[0].review_summary)
        self.assertIsNone(saved.candidates[1].review_summary)
        self.assertEqual(self.store.document_counts(state.id)["tv"], {"rating": 1, "review": 1})

    def test_chat_receives_price_and_screen_sources_from_live_scan(self) -> None:
        checked = now()
        candidate = Candidate(id="tcl", name="TCL 55P7L", model_code="55P7L", note="", evidence=[
            Evidence(id="price", field="price_try", value=29093, verification="verified",
                     source_label="Amazon", source_url="https://shop.example/amazon",
                     checked_at=checked, mode="live"),
        ])
        state = Research(request="TCL TV", mode="model", confirmed=True, researched=True,
                         brief=Brief(category="television"), candidates=[candidate])
        self.store.create(state)
        docs = [("tcl", SourceDocument(source_url=url, model_code="55P7L", kind=kind,
                                        mode="live", checked_at=checked, text=text))
                for kind, url, text in (
                    ("offer", "https://shop.example/amazon", "29,093 TL"),
                    ("offer", "https://shop.example/other", "31,476 TL"),
                    ("specification", "https://shop.example/spec", "Screen size: 55 inch"),
                    ("specification", "https://shop.example/spec", "Bluetooth: Yes"),
                )]
        self.assertTrue(self.store.save(state, 1, sources=docs))
        self.client.post(f"{BASE}/session", json={
            "mode": "local", "base_url": "http://localhost:8001/v1", "model": "test-model",
        })
        self.model_responses["Act as DeciMate"] = json.dumps({
            "intent": "advice", "response": "The price is 29,093 TL and the screen is 55 inches.",
        })
        response = self.client.post(f"{BASE}/research/{state.id}/needs-reply", json={
            "turn_count": 0, "answer": "TCL 55P7L price and screen size sources?",
        })
        self.assertEqual(response.status_code, 200, response.text)
        context = json.loads(self.local_calls[-1][2]["messages"][1]["content"])
        sources = context["retrieved_sources"]
        self.assertIn("https://shop.example/amazon", [p["source_url"] for p in sources])
        self.assertIn("Screen size: 55 inch", [p["text"] for p in sources])

    def test_named_product_retrieval_excludes_other_products_and_deduplicates_source(self) -> None:
        state = Research(request="TCL TV", mode="model", confirmed=True, researched=True,
                         brief=Brief(category="television"), candidates=[
                             Candidate(id="tcl", name="TCL 55P7L television", model_code="55P7L", note="", evidence=[]),
                             Candidate(id="onvo", name="Onvo 55VQ90F3UA television", model_code="55VQ90F3UA", note="", evidence=[]),
                         ])
        self.store.create(state)
        docs = [(cid, SourceDocument(source_url=f"https://shop.example/{cid}", model_code=code,
                                     kind="offer", mode="live", checked_at=now(), text="30,949 TL"))
                for cid, code in (("tcl", "55P7L"), ("onvo", "55VQ90F3UA"))]
        self.assertTrue(self.store.save(state, 1, sources=docs))
        passage = next(p for p in self.store.list_passages(state.id, "", "55P7L") if p.kind == "offer")
        self.client.post(f"{BASE}/session", json={
            "mode": "local", "base_url": "http://localhost:8001/v1", "model": "test-model",
        })
        url = str(passage.source_url)
        self.model_responses["Act as DeciMate"] = json.dumps({
            "intent": "advice", "response": f"30,949 TL: {url}", "source_ids": [passage.id],
        })
        response = self.client.post(f"{BASE}/research/{state.id}/needs-reply", json={
            "turn_count": 0, "answer": "TCL 55P7L fiyatı 30,949 TL kaynağı nedir?",
        })
        self.assertEqual(response.status_code, 200, response.text)
        context = json.loads(self.local_calls[-1][2]["messages"][1]["content"])
        self.assertEqual({p["candidate_id"] for p in context["retrieved_sources"]}, {"tcl"})
        self.assertEqual({p["kind"] for p in context["retrieved_sources"]}, {"offer"})
        self.assertEqual(response.json()["needs_turns"][-1]["response"].count(url), 1)

        self.model_responses["Act as DeciMate"] = json.dumps({"intent": "advice", "response": "Bu model için kayıtlı kaynak yok."})
        missing = self.client.post(f"{BASE}/research/{state.id}/needs-reply", json={
            "turn_count": 1, "answer": "TCL 65C855 fiyatı nedir?",
        })
        self.assertEqual(missing.status_code, 200, missing.text)
        context = json.loads(self.local_calls[-1][2]["messages"][1]["content"])
        self.assertEqual(context["retrieved_sources"], [])

    def test_chat_citations_resolve_only_retrieved_passages(self) -> None:
        candidate = next(item for item in self.research.candidates
                         if item.model_code and item.status != "eliminated" and not item.withdrawn)
        review = SourceDocument(source_url="https://reviews.example/tv#r1", model_code=candidate.model_code,
                                kind="review", mode="live", checked_at=now(), text="Kurulum kolaydı.")
        self.assertTrue(self.store.save(self.research, 1, sources=[(candidate.id, review)]))
        passage = next(p for p in self.store.list_passages(self.research.id, "", candidate.model_code)
                       if p.kind == "review")
        self.client.post(f"{BASE}/session", json={
            "mode": "local", "base_url": "http://localhost:8001/v1", "model": "test-model",
        })
        self.model_responses["Act as DeciMate"] = json.dumps({
            "intent": "advice", "response": "Kurulum kolay bulunmuş.", "source_ids": [passage.id],
        })
        payload = {"turn_count": 0, "answer": "Kurulum kolay mı?"}
        result = self.client.post(self.path + "/needs-reply", json=payload)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertIn(str(review.source_url), result.json()["needs_turns"][-1]["response"])
        context = json.loads(self.local_calls[-1][2]["messages"][1]["content"])
        self.assertIn(passage.id, [p["passage_id"] for p in context["retrieved_sources"]])
        self.model_responses["Act as DeciMate"] = json.dumps({
            "intent": "advice", "response": "Kurulum kolay.", "source_ids": ["invented"],
        })
        rejected = self.client.post(self.path + "/needs-reply", json=payload | {"turn_count": 1})
        self.assertEqual(rejected.status_code, 502)

    def setUp(self) -> None:
        directory = self.enterContext(TemporaryDirectory())
        self.database = Path(directory) / "research.sqlite3"
        self.clock = 0.0
        self.sessions = ModelSessions(ttl_seconds=10, clock=lambda: self.clock)
        self.accounts = LocalAccounts(self.database.with_suffix(".accounts.sqlite3"))
        self.accounts.start()
        self.local_calls = []
        self.local_status = 200
        self.catalog_models: list[str] = []
        self.model_responses: dict[str, str] = {}
        self.discovery = AsyncMock(return_value=[])
        self.store = ResearchStore(self.database)
        self.store.start()
        self.addCleanup(self.store.close)
        self.brief = Brief(category="television", budget_try=30_000, min_screen_inches=50)
        self.research = Research(brief=self.brief, request="A TV for movies.", confirmed=True)
        complete_research(self.research, FixtureCatalog().discover(self.brief))
        self.store.create(self.research)
        self.path = f"{BASE}/research/{self.research.id}"
        app = FastAPI()
        app.include_router(local_account_router(self.accounts, self.sessions.disconnect_owner))
        app.include_router(research_router(self.store, DemoBriefInterpreter(), FixtureCatalog(), self.accounts))
        app.include_router(agent_model_router(
            self.store, self.accounts, gateway=ModelGateway(local_transport=httpx.MockTransport(self.local_model)),
            sessions=self.sessions, discover_sources=self.discovery,
        ))
        self.client = self.enterContext(TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 50000)))

    def local_model(self, request: httpx.Request) -> httpx.Response:
        self.local_calls.append((str(request.url), request.headers.get("authorization"), json.loads(request.content) if request.content else None))
        if self.local_status != 200:
            return httpx.Response(self.local_status, json={"error": TEST_KEY})
        if request.method == "GET" and request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": model} for model in self.catalog_models]})
        system = self.local_calls[-1][2]["messages"][0]["content"]
        content = next((value for prefix, value in self.model_responses.items() if system.startswith(prefix)), "Check the source.")
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    def test_catalog_distinguishes_missing_image_metadata_from_false(self) -> None:
        body = {"data": [
            {"id": "a", "architecture": {"input_modalities": ["text", "image"]}},
            {"id": "b", "capabilities": {"vision": False}},
            {"id": "c"},
        ]}
        response = httpx.Response(200, json=body, request=httpx.Request("GET", "http://localhost/v1/models"))
        with patch.object(httpx.AsyncClient, "get", return_value=response):
            result = self.client.post(f"{BASE}/models?role=vision", json={
                "mode": "local", "base_url": "http://localhost",
            })
        self.assertEqual([m.get("image_input") for m in result.json()["models"]], [True, False, None])

    def test_image_check_uses_synthetic_jpeg_and_caches_per_connection(self) -> None:
        path = f"{BASE}/session"
        conn = {"mode": "local", "base_url": "http://localhost:9000", "model": "alpha"}
        initial = self.client.post(path, json=conn).json()
        params = {"connection_id": initial["connection_id"]}
        self.assertFalse(initial["image_checked"])
        jpeg, expected = challenge()
        self.assertTrue(jpeg.startswith("/9j/"))
        self.model_responses["Describe the shapes"] = json.dumps({"objects": expected})
        with patch("decimate_api.model_connection.vision.challenge", return_value=(jpeg, expected)):
            verified = self.client.post(path + "/vision", params=params).json()
            self.assertEqual(verified["image_support"], "supported")
            self.assertTrue(verified["json_verified"])
            content = self.local_calls[-1][2]["messages"][1]["content"]
            self.assertEqual(content[1]["image_url"]["url"], "data:image/jpeg;base64," + jpeg)
            self.assertEqual(self.client.post(path + "/vision", params=params).json(), verified)
            self.assertEqual(len(self.local_calls), 2)
            self.model_responses["Describe the shapes"] = '{"objects":["a","b","c"]}'
            retry = self.client.post(path + "/vision", params={**params, "force": True}).json()
            self.assertEqual(retry["image_support"], "unknown")
        self.assertFalse(self.client.post(path, json=conn).json()["image_checked"])
        self.assertEqual(self.client.post(path + "/vision", params=params).status_code, 409)

    def test_image_rejection_and_transient_errors_do_not_disconnect_text(self) -> None:
        path = f"{BASE}/session"
        self.model_responses["Reply with"] = '{"status":"OK"}'
        conn = {"mode": "local", "base_url": "http://localhost:9000", "model": "text-only"}
        session = self.client.post(path, json=conn).json()
        params = {"connection_id": session["connection_id"], "force": True}
        for code, reason, support in [
            (400, "This model does not support images.", "unsupported"),
            (400, "Invalid request", "unknown"), (429, "Rate limited", "unknown"),
            (503, "Service down", "unknown"), (401, "Unauthorized", "unknown"),
        ]:
            with self.subTest(code=code), patch.object(ModelGateway, "_local", side_effect=httpx.HTTPStatusError(
                reason, request=httpx.Request("POST", conn["base_url"]), response=httpx.Response(code, text=reason),
            )):
                result = self.client.post(path + "/vision", params=params).json()
                self.assertEqual(result["image_support"], support)
                self.assertTrue(result["connected"])
                self.assertTrue(result["json_verified"])
        with patch.object(ModelGateway, "complete", side_effect=TimeoutError):
            self.assertEqual(self.client.post(path + "/vision", params=params).json()["image_support"], "unknown")
        self.assertEqual(self.client.post(path + "/test").status_code, 200)

    def test_vision_session_expiry_never_selects_primary_implicitly(self) -> None:
        path = f"{BASE}/session"
        conn = {"mode": "local", "base_url": "http://localhost:9000", "model": "camera"}
        self.client.post(path + "?role=vision", json={**conn, "api_key": TEST_KEY})
        token = self.client.cookies.get(VISION_COOKIE)
        self.assertIsNone(self.sessions.get(token))
        self.assertFalse(self.client.get(path).json()["connected"])
        self.clock = 5
        primary = self.client.post(path, json={**conn, "model": "primary"}).json()
        self.assertIsNone(self.local_calls[-1][1])
        self.clock = 11
        expired = self.client.get(path + "?role=vision").json()
        self.assertTrue(expired["selected"])
        self.assertEqual(expired["image_support"], "disconnected")
        self.assertEqual(self.client.get(path).json(), primary)
        self.client.delete(path + "?role=vision")
        self.assertFalse(self.client.get(path + "?role=vision").json()["selected"])

    def test_vision_cloud_key_and_presets_stay_separate_until_logout(self) -> None:
        self.client.post("/api/account/register", json={"username": "photo-user", "password": "test-password"})
        path = f"{BASE}/session"
        cloud = {"mode": "cloud", "provider": "mistral", "model": "alpha"}
        with patch.object(ModelGateway, "_cloud", return_value="OK"):
            self.client.post(path, json={**cloud, "api_key": TEST_KEY})
            self.assertEqual(self.client.post(path + "?role=vision", json=cloud).status_code, 422)
            vision = self.client.post(path + "?role=vision&save_settings=true", json={**cloud, "api_key": "second-key"})
            self.assertTrue(vision.json()["connected"])
            self.assertNotIn("second-key", vision.text)
            self.assertEqual(self.client.get(f"{BASE}/profiles").json(), [])
        self.client.post("/api/account/logout")
        for cookie in (COOKIE_NAME, VISION_COOKIE):
            self.assertIsNone(self.client.cookies.get(cookie))
        self.assertNotIn(b"second-key", self.accounts.path.read_bytes())

    def test_connected_workflow_uses_model_sources_and_preserves_python_checks(self) -> None:
        self.model_responses["Turn the user's buying request"] = json.dumps({
            "brief": {"category": "television", "budget_try": 24_000, "min_screen_inches": 50},
        })
        self.model_responses["Extract products"] = json.dumps({"candidates": [
            {"source_index": 0, "name": "North 55", "description_quote": "North 55 · 55 inç", "price_try": {"value": 23999.5, "quote": "23.999,50 TL"},
                "screen_inches": {"value": 55, "quote": "55 inç"}},
            {"source_index": 1, "name": "East 50", "description_quote": "Invented description", "price_try": {"value": 20_000, "quote": "25.000 TL"},
                "screen_inches": {"value": 50, "quote": "50 inç"}},
            {"source_index": 0, "name": "Invented TV"},
        ]})
        message = {"request": "Film için televizyon arıyorum, bütçem 24 bin lira, en az 50 inç."}
        sources = {"sources": [
            {"url": "https://catalog.example/north", "text": "North 55 · 55 inç · 23.999,50 TL", "checked": True},
            {"url": "https://catalog.example/east", "text": "East 50 · 50 inç · 25.000 TL", "checked": False},
        ]}
        self.assertEqual(self.client.post(f"{BASE}/research", json=message).status_code, 409)
        result = self.client.post(f"{BASE}/session", json={
            "mode": "local", "base_url": "http://localhost:8001/v1", "model": "test-model", "api_key": TEST_KEY,
        })
        self.assertEqual(result.status_code, 200, result.text)
        result = self.client.post(f"{BASE}/research", json=message)
        self.assertEqual(result.status_code, 201, result.text)
        draft = result.json()
        self.assertEqual(draft["mode"], "model")
        self.assertFalse(draft["confirmed"])
        self.assertEqual(draft["brief"]["budget_try"], 24_000)
        self.assertEqual(self.local_calls[-1][2]["messages"][1]["content"], message["request"])
        model_path = f"{BASE}/research/{draft['id']}"
        shared_path = f"/api/research/{draft['id']}"
        self.assertEqual(self.client.post(f"{model_path}/run", json=sources).status_code, 409)
        self.assertEqual(self.client.put(f"{shared_path}/brief", json=draft["brief"]).status_code, 200)
        self.assertEqual(self.client.post(f"{shared_path}/run").status_code, 409)
        self.assertEqual(self.client.post(f"{shared_path}/candidates", json={
            "name": "Manual", "source_url": "https://catalog.example/manual",
        }).status_code, 409)
        result = self.client.post(f"{model_path}/run", json=sources)
        self.assertEqual(result.status_code, 200, result.text)
        north, east = result.json()["candidates"]
        self.assertEqual(north["name"], "North 55")
        self.assertEqual(north["note"], "North 55 · 55 inç")
        self.assertNotIn("Invented", east["note"])
        self.assertEqual(north["evidence"][0]["quote"], "23.999,50 TL")
        self.assertEqual(north["evidence"][0]["value"], 23999.5)
        self.assertEqual(north["evidence"][0]["source_url"], "https://catalog.example/north")
        self.assertEqual(east["evidence"][0]["verification"], "unknown")
        self.assertIsNone(east["evidence"][0]["value"])
        self.assertEqual(east["evidence"][1]["verification"], "unverified")
        self.assertEqual(self.client.get(shared_path).json(), result.json())
        analysis = self.client.get(f"{model_path}/analysis").json()
        self.assertEqual(analysis["advice"]["eligible_candidate_ids"], [north["id"]])
        self.assertEqual(analysis["advice"]["pending_candidate_ids"], [east["id"]])
        self.assertEqual(self.client.post(f"{model_path}/explanation").json(), {"text": "Check the source."})
        self.assertEqual(len(self.local_calls), 4)
        self.client.delete(f"{BASE}/session")
        self.assertEqual(self.client.post(f"{model_path}/run", json=sources).status_code, 409)
        self.assertEqual(self.client.get(shared_path).json(), result.json())

    def test_model_reply_and_product_search_reuse_the_saved_brief(self) -> None:
        self.model_responses["Turn the user's buying request"] = json.dumps({
            "brief": {"category": "laptop", "preferences": ["Portability"]},
        })
        self.client.post(f"{BASE}/session", json={
            "mode": "local", "base_url": "http://localhost:8001/v1", "model": "test-model",
        })
        draft = self.client.post(f"{BASE}/research", json={"request": "I need a portable laptop."}).json()
        self.assertEqual(draft["needs_field"], "budget")
        path = f"{BASE}/research/{draft['id']}"
        self.model_responses["Act as DeciMate"] = json.dumps({
            "intent": "update", "brief": {"budget_try": 35_000},
        })
        reply = self.client.post(path + "/needs-reply", json={"turn_count": 0, "answer": "35k"})
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertEqual(reply.json()["brief"]["preferences"], ["Portability"])
        self.assertEqual(reply.json()["brief"]["category"], "laptop")
        self.assertEqual(reply.json()["needs_turns"][0]["answer"], "35k")
        self.assertEqual(self.client.post(path + "/run").status_code, 409)
        self.discovery.assert_not_awaited()
        self.client.put(f"/api/research/{draft['id']}/brief", json=reply.json()["brief"])
        self.discovery.return_value = [Source(url="https://catalog.example/laptop", text="Air 14 costs 34,000 TL.")]
        self.model_responses["Extract products"] = json.dumps({"candidates": [
            {"source_index": 0, "name": "Air 14", "price_try": {"value": 34000, "quote": "34,000 TL"}},
        ]})
        run = self.client.post(path + "/run")
        self.assertEqual(run.status_code, 200, run.text)
        self.assertEqual(self.discovery.await_args.args[0].budget_try, 35_000)
        price = run.json()["candidates"][0]["evidence"][0]
        self.assertEqual(price["verification"], "unverified")
        self.assertEqual(price["source_label"], "Product search excerpt")

    def test_indirect_source_request_uses_one_model_reply(self) -> None:
        self.client.post(f"{BASE}/session", json={
            "mode": "local", "base_url": "http://localhost:8001/v1", "model": "test-model",
        })
        self.model_responses["Act as DeciMate"] = '{"intent":"source","result_source":"used"}'
        count = len(self.local_calls)
        saved = self.client.post(self.path + "/needs-reply", json={
            "turn_count": 0, "answer": "I'd prefer something that has already had an owner.",
        }).json()
        self.assertEqual(len(self.local_calls), count + 1)
        self.assertEqual(saved["result_source"], "used")
        self.assertIsNone(saved["follow_up"])
        self.assertEqual(saved["brief"], self.research.brief.model_dump(mode="json"))

    def test_model_gives_advice_in_existing_demo_conversation_without_changing_research(self) -> None:
        self.research.needs_field = "revision"
        self.research.follow_up = "What would you like to change?"
        self.assertTrue(self.store.save(self.research, 1))
        self.model_responses["Act as DeciMate"] = json.dumps({
            "intent": "advice", "response": "Compare the eligible TVs. Which matters more, screen size or price?",
        })
        connected = self.client.post(f"{BASE}/session", json={
            "mode": "local", "base_url": "http://localhost:8001/v1", "model": "test-model",
        })
        self.assertEqual(connected.status_code, 200)
        for index, question in enumerate(("im trying to find the best fit for me", "idk any suggestions?")):
            reply = self.client.post(self.path + "/needs-reply", json={
                "turn_count": index, "brief_version": self.research.brief_version, "answer": question,
            })
            self.assertEqual(reply.status_code, 200, reply.text)
            saved = reply.json()
            self.assertIn("Compare the eligible TVs", saved["needs_turns"][-1]["response"])
            self.assertIsNone(saved["follow_up"])
            self.assertEqual(saved["mode"], "demo")
            self.assertEqual(saved["brief"], self.research.brief.model_dump(mode="json"))
            self.assertEqual(saved["history"], self.research.model_dump(mode="json")["history"])
            self.assertEqual(saved["candidates"], self.research.model_dump(mode="json")["candidates"])
        context = json.loads(self.local_calls[-1][2]["messages"][1]["content"])
        self.assertEqual(context["answer"], "idk any suggestions?")
        self.assertEqual(context["recent_turns"][-1]["answer"], "im trying to find the best fit for me")
        self.assertIn("Balanced 50", [product["name"] for product in context["products"]])
        self.discovery.assert_not_awaited()

    def test_advice_does_not_turn_a_price_question_into_a_budget_change(self) -> None:
        research = Research(request="Laptop for work.", brief=Brief(category="laptop"), mode="model",
                            needs_field="budget", follow_up="What is your maximum budget?")
        self.store.create(research)
        self.client.post(f"{BASE}/session", json={
            "mode": "local", "base_url": "http://localhost:8001/v1", "model": "test-model",
        })
        self.model_responses["Act as DeciMate"] = json.dumps({
            "intent": "advice", "response": "It depends on what work you want to do.",
            "brief": {"budget_try": 35_000},
        })
        reply = self.client.post(f"{BASE}/research/{research.id}/needs-reply", json={
            "turn_count": 0, "answer": "Would 35,000 TL be enough?",
        })
        self.assertEqual(reply.status_code, 200, reply.text)
        saved = reply.json()
        self.assertIsNone(saved["brief"]["budget_try"])
        self.assertEqual(saved["follow_up"], research.follow_up)
        self.assertIn("what work", saved["needs_turns"][-1]["response"])

    def test_explicit_minimum_overrides_model_guess_of_a_maximum(self) -> None:
        self.model_responses["Turn the user's buying request"] = json.dumps({
            "brief": {"category": "laptop", "budget_try": 20_000},
        })
        self.client.post(f"{BASE}/session", json={
            "mode": "local", "base_url": "http://localhost:8001/v1", "model": "test-model",
        })
        result = self.client.post(f"{BASE}/research", json={"request": "Laptop with a minimum 20k TL budget."})
        self.assertEqual(result.status_code, 201, result.text)
        draft = result.json()
        self.assertEqual(draft["brief"]["min_budget_try"], 20_000)
        self.assertIsNone(draft["brief"]["budget_try"])
        self.assertIn("the most you want to spend", draft["follow_up"])

    def test_explicit_no_price_limit_overrides_model_budget_and_question(self) -> None:
        self.model_responses["Turn the user's buying request"] = json.dumps({
            "brief": {"category": "television", "budget_try": 30_000},
            "follow_up": "What is your maximum budget?",
        })
        response = self.client.post(f"{BASE}/session", json={
            "mode": "local", "base_url": "http://localhost:8001/v1", "model": "test-model",
        })
        self.assertEqual(response.status_code, 200, response.text)
        result = self.client.post(f"{BASE}/research", json={"request": "I need a TV with no price limit."})
        self.assertEqual(result.status_code, 201, result.text)
        draft = result.json()
        self.assertIsNone(draft["brief"]["budget_try"])
        self.assertIsNone(draft["follow_up"])

    def test_model_grounded_requirements_and_live_search_refresh_preserve_saved_product(self) -> None:
        self.client.post(f"{BASE}/session", json={
            "mode": "local", "base_url": "http://localhost:8001/v1", "model": "test-model",
        })
        self.model_responses["Turn the user's buying request"] = json.dumps({
            "brief": {
                "category": "television", "budget_try": 30_000, "use_cases": ["Movies"],
                "requirements": [{"name": "Width", "value": "120 cm", "comparison": "at_most", "required": True}],
            },
            "follow_up": "What color would you prefer?",
        })
        draft = self.client.post(f"{BASE}/research", json={
            "request": "A TV under 30,000 TL for movies. Width must be at most 120 cm.",
        }).json()
        self.assertIsNone(draft["follow_up"])
        self.assertEqual(draft["brief"]["use_cases"], ["Movies"])
        path = f"/api/research/{draft['id']}"
        model_path = f"{BASE}/research/{draft['id']}"
        self.assertEqual(self.client.put(path + "/brief", json=draft["brief"]).status_code, 200)
        self.model_responses["Extract products"] = json.dumps({"candidates": [{
            "source_index": 0, "name": "North 50", "price_try": {"value": 28_000, "quote": "28,000 TL"},
            "attributes": [
                {"name": "Width", "value": "118 cm", "quote": "118 cm wide"},
                {"name": "Depth", "value": "20 cm", "quote": "120 cm deep"},
            ],
        }]})
        sources = {"sources": [{"url": "https://catalog.example/north", "text": "North 50, 28,000 TL, 118 cm wide, 120 cm deep.", "checked": True}]}
        first = self.client.post(model_path + "/run", json=sources)
        self.assertEqual(first.status_code, 200, first.text)
        product = first.json()["candidates"][0]
        self.assertEqual(product["status"], "active")
        self.assertEqual([item["name"] for item in product["attributes"]], ["Width"])
        self.assertEqual(self.client.get(f"{path}/evidence/{product['attributes'][0]['id']}").json()["value"], "118 cm")
        self.assertEqual(self.client.post(path + f"/candidates/{product['id']}/decision", json={"action": "shortlist"}).status_code, 200)

        self.model_responses["Act as DeciMate"] = json.dumps({"intent": "update", "brief": {"budget_try": 35_000}})
        edited = self.client.post(model_path + "/needs-reply", json={"turn_count": 0, "answer": "Raise the budget to 35,000 TL."})
        self.assertEqual(edited.status_code, 200, edited.text)
        self.assertTrue(edited.json()["refresh_pending"])
        self.assertTrue(edited.json()["candidates"][0]["on_shortlist"])
        refreshed = self.client.post(model_path + "/run", json=sources)
        self.assertEqual(refreshed.status_code, 200, refreshed.text)
        self.assertFalse(refreshed.json()["refresh_pending"])
        self.assertEqual(len(refreshed.json()["candidates"]), 1)
        self.assertTrue(refreshed.json()["candidates"][0]["on_shortlist"])

    def test_authenticated_catalog_and_connect_save_restore_the_preset_without_its_key(self) -> None:
        self.catalog_models = ["local-one", "local-two", TEST_KEY]
        self.client.post("/api/account/register", json={"username": "catalog-user", "password": "test-password"})
        profile = {"mode": "local", "base_url": "http://localhost:8001", "model": "local-two"}
        catalog = self.client.post(f"{BASE}/models", json={**profile, "api_key": TEST_KEY})
        self.assertEqual(catalog.status_code, 200, catalog.text)
        self.assertEqual([item["id"] for item in catalog.json()["models"]], ["local-one", "local-two"])
        self.assertNotIn(TEST_KEY, catalog.text)
        self.assertEqual(self.local_calls[-1][1], f"Bearer {TEST_KEY}")
        self.assertEqual(self.client.post(f"{BASE}/session?save_settings=true", json={**profile, "api_key": TEST_KEY}).status_code, 200)
        reloaded = self.client.get(f"{BASE}/profiles").json()
        self.assertEqual([(item["model"], item["base_url"]) for item in reloaded], [("local-two", "http://127.0.0.1:8001/v1")])
        self.assertEqual(self.client.post(f"{BASE}/models", json=profile).status_code, 200)
        self.assertEqual(self.local_calls[-1][1], f"Bearer {TEST_KEY}")
        self.assertNotIn(TEST_KEY.encode(), self.accounts.path.read_bytes())

    def test_cloud_presets_only_reuse_keys_for_the_active_provider(self) -> None:
        with patch.object(ModelGateway, "_cloud", new_callable=AsyncMock, return_value="OK"), patch(
            "decimate_api.model_connection.gateway.list_catalog", new_callable=AsyncMock, return_value=[],
        ) as lookup:
            cloud = {"mode": "cloud", "provider": "mistral", "model": "catalog-model"}
            self.assertEqual(self.client.post(f"{BASE}/session", json={**cloud, "api_key": TEST_KEY}).status_code, 200)
            other = {**cloud, "provider": "openai"}
            self.assertEqual(self.client.post(f"{BASE}/models", json=other).status_code, 401)
            self.assertEqual(self.client.post(f"{BASE}/session", json=other).status_code, 422)
            lookup.assert_not_awaited()
            self.assertEqual(self.client.post(f"{BASE}/models", json=cloud).status_code, 200)
            self.assertEqual(lookup.await_args.args[2:], ("mistral", TEST_KEY))
            self.assertEqual(self.client.post(f"{BASE}/session", json=cloud).status_code, 200)

    def test_cloud_catalog_routes_only_to_the_detected_or_chosen_provider(self) -> None:
        with patch("decimate_api.model_connection.gateway.list_catalog", new_callable=AsyncMock) as lookup:
            lookup.return_value = [{"id": "gemini-test", "label": "Gemini Test"}]
            unknown = self.client.post(f"{BASE}/models", json={"mode": "cloud", "api_key": TEST_KEY})
            self.assertTrue(unknown.json()["needs_provider"])
            lookup.assert_not_awaited()
            gemini = self.client.post(f"{BASE}/models", json={"mode": "cloud", "api_key": "AIza-test"})
            self.assertEqual(gemini.json()["provider"], "gemini")
            self.assertEqual(lookup.await_args.args[2], "gemini")
            chosen = self.client.post(f"{BASE}/models", json={"mode": "cloud", "provider": "mistral", "api_key": TEST_KEY})
            self.assertEqual(chosen.json()["provider"], "mistral")
            self.assertEqual(lookup.await_args.args[2], "mistral")

    def test_local_profiles_survive_process_restart_without_provider_keys(self) -> None:
        url = f"{BASE}/profiles"
        account = self.client.post("/api/account/register", json={"username": "tester", "password": "test-password"})
        self.assertEqual(account.status_code, 201, account.text)
        self.assertEqual(self.client.get(url).json(), [])
        local = {"mode": "local", "base_url": "http://localhost:8001", "model": "omlx-tv"}
        cloud = {"mode": "cloud", "model": "test-cloud-model", "provider": "openai"}
        rejected = self.client.post(url, json={**local, "api_key": TEST_KEY})
        self.assertEqual(rejected.status_code, 422)
        self.assertNotIn(TEST_KEY, rejected.text)
        self.assertEqual(self.client.post(url, json=local, headers={"Origin": "https://other.test"}).status_code, 403)
        self.assertEqual(self.client.post(url, json=local).status_code, 201)
        result = self.client.post(url, json=cloud)
        self.assertEqual(result.status_code, 201, result.text)
        saved = result.json()
        self.assertEqual([item["model"] for item in saved], ["test-cloud-model", "omlx-tv"])
        self.assertEqual(saved[1]["base_url"], "http://127.0.0.1:8001/v1")
        self.assertNotIn(TEST_KEY.encode(), self.accounts.path.read_bytes())
        with TestClient(create_app(self.database), base_url="http://127.0.0.1:8000", client=("127.0.0.1", 50000)) as restarted:
            restarted.cookies.update(self.client.cookies)
            self.assertEqual(restarted.get(url).json(), saved)
            self.assertFalse(restarted.get(f"{BASE}/session").json()["connected"])

    def test_provider_key_rejection_is_separate_from_the_origin_check(self) -> None:
        self.local_status = 401
        payload = {"mode": "local", "base_url": "http://localhost:8001/v1", "model": "test-model"}
        missing = self.client.post(f"{BASE}/session", json=payload)
        self.assertEqual(missing.status_code, 502)
        self.assertEqual(missing.json()["detail"], "The local endpoint requires an API key.")
        rejected = self.client.post(f"{BASE}/session", json={**payload, "api_key": TEST_KEY})
        self.assertEqual(rejected.status_code, 502)
        self.assertEqual(rejected.json()["detail"], "The model provider rejected the API key.")
        self.assertEqual(self.local_calls[-1][1], f"Bearer {TEST_KEY}")
        self.assertNotIn(TEST_KEY, rejected.text)

    def test_local_endpoint_runs_the_agent_report_through_openai_compatible_http(self) -> None:
        response = self.client.post(f"{BASE}/session", json={
            "mode": "local", "base_url": "http://localhost:11434", "model": "test-model", "api_key": TEST_KEY,
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn(TEST_KEY, response.text + response.headers["set-cookie"])
        self.assertIn("HttpOnly", response.headers["set-cookie"])
        self.assertIn("SameSite=strict", response.headers["set-cookie"])
        self.assertEqual(self.local_calls[0][:2], (
            "http://127.0.0.1:11434/v1/chat/completions", f"Bearer {TEST_KEY}",
        ))
        explanation = self.client.post(f"{self.path}/explanation")
        self.assertEqual(explanation.json(), {"text": "Check the source."})
        report = json.loads(self.local_calls[1][2]["messages"][1]["content"])
        self.assertEqual(report["advice"]["next_step"], "compare_candidates")
        self.assertEqual(self.store.get(self.research.id)[0], self.research)
        self.assertNotIn(TEST_KEY.encode(), self.database.read_bytes())

        self.clock = 11
        self.assertFalse(self.client.get(f"{BASE}/session").json()["connected"])
        self.assertIsNone(self.sessions.get(self.client.cookies.get(COOKIE_NAME)))
        self.assertEqual(self.client.post(f"{self.path}/explanation").status_code, 409)

    def test_cloud_key_flows_to_litellm_and_is_redacted_in_the_response(self) -> None:
        fake = AsyncMock(return_value=SimpleNamespace(choices=[
            SimpleNamespace(message=SimpleNamespace(content=f"Reasoning. {TEST_KEY}")),
        ]))
        with patch.dict("os.environ", {"LITELLM_LOCAL_MODEL_COST_MAP": "True"}), patch("litellm.acompletion", fake):
            response = self.client.post(f"{BASE}/session", json={
                "mode": "cloud", "provider": "openai", "model": "test-cloud-model", "api_key": TEST_KEY,
            })
            self.assertEqual(response.status_code, 200, response.text)
            self.assertNotIn(TEST_KEY, response.text)
            explanation = self.client.post(f"{self.path}/explanation")
            self.assertEqual(explanation.json(), {"text": "Reasoning. [redacted]"})
            self.assertEqual(fake.await_count, 2)
            self.assertEqual(fake.await_args.kwargs["model"], "openai/test-cloud-model")
            self.assertEqual(fake.await_args.kwargs["api_base"], "https://api.openai.com/v1")
            self.assertEqual(fake.await_args.kwargs["api_key"], TEST_KEY)
            self.assertTrue(fake.await_args.kwargs["no-log"])
            self.assertNotIn(TEST_KEY, json.dumps(fake.await_args.kwargs["messages"]))
        token = self.client.cookies.get(COOKIE_NAME)
        self.assertFalse(self.client.delete(f"{BASE}/session").json()["connected"])
        self.assertIsNone(self.sessions.get(token))
        self.assertEqual(self.client.post(f"{self.path}/explanation").status_code, 409)

    def test_rejects_unapproved_hosts_and_cross_origin_connection_without_echoing_key(self) -> None:
        payload = {
            "mode": "local", "base_url": "http://169.254.169.254/v1", "model": "test-model", "api_key": TEST_KEY,
        }
        rejected = self.client.post(f"{BASE}/session", json=payload)
        self.assertEqual(rejected.status_code, 422)
        self.assertNotIn(TEST_KEY, rejected.text)
        rejected = self.client.post(f"{BASE}/session", json={**payload, "base_url": "http://localhost:11434"},
            headers={"Origin": "https://other.test"})
        self.assertEqual(rejected.status_code, 403)
        self.assertEqual(self.local_calls, [])

    def test_main_app_exposes_read_only_analysis_without_model_configuration(self) -> None:
        with TestClient(create_app(self.database)) as app_client:
            response = app_client.get(f"{self.path}/analysis")
            self.assertEqual(response.status_code, 200, response.text)
            report = response.json()
            self.assertEqual(report["advice"]["eligible_candidate_ids"], ["frame-55", "balanced-50"])
            self.assertEqual(report["advice"]["pending_candidate_ids"], ["unclear-50", "archive-55"])
            self.assertEqual(self.store.get(self.research.id)[0], self.research)

    def test_https_connection_issues_a_secure_session_cookie(self) -> None:
        app = FastAPI()
        app.include_router(agent_model_router(
            self.store, self.accounts, gateway=ModelGateway(local_transport=httpx.MockTransport(self.local_model)),
        ))
        with TestClient(app, base_url="https://decimate.test") as client:
            response = client.post(f"{BASE}/session", json={
                "mode": "local", "base_url": "http://localhost:11434/v1", "model": "test-model",
            }, headers={"Origin": "https://decimate.test"})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertIn("Secure", response.headers["set-cookie"])
            self.assertIn("HttpOnly", response.headers["set-cookie"])
            self.assertTrue(client.get(f"{BASE}/session").json()["connected"])

    def test_mistral_provider_lifecycle_key_update_and_rate_limit(self) -> None:
        fake = AsyncMock(return_value=SimpleNamespace(choices=[
            SimpleNamespace(message=SimpleNamespace(content=f"OK {TEST_KEY}")),
        ]))
        with patch.dict("os.environ", {"LITELLM_LOCAL_MODEL_COST_MAP": "True"}), patch("litellm.acompletion", fake):
            connect_resp = self.client.post(f"{BASE}/session", json={
                "mode": "cloud", "provider": "mistral", "model": "mistral-small-latest", "api_key": TEST_KEY,
            })
            self.assertEqual(connect_resp.status_code, 200, connect_resp.text)
            status = connect_resp.json()
            self.assertTrue(status["connected"])
            self.assertEqual(status["provider"], "mistral")
            self.assertEqual(status["model"], "mistral-small-latest")
            self.assertTrue(status["has_api_key"])
            self.assertNotIn(TEST_KEY, connect_resp.text)
            self.assertEqual(fake.await_args.kwargs["model"], "mistral/mistral-small-latest")
            self.assertEqual(fake.await_args.kwargs["api_base"], "https://api.mistral.ai/v1")
            self.assertEqual(fake.await_args.kwargs["api_key"], TEST_KEY)
            self.assertTrue(fake.await_args.kwargs["no-log"])

            # Re-verify active session key without re-typing key
            retest = self.client.post(f"{BASE}/session/test")
            self.assertEqual(retest.status_code, 200, retest.text)
            self.assertTrue(retest.json()["has_api_key"])
            self.assertNotIn(TEST_KEY, retest.text)

            # Update provider key and model ID cleanly
            new_key = "updated-mistral-secret-key"
            updated = self.client.post(f"{BASE}/session", json={
                "mode": "cloud", "provider": "mistral", "model": "mistral/mistral-large-latest", "api_key": new_key,
            })
            self.assertEqual(updated.status_code, 200, updated.text)
            self.assertEqual(updated.json()["model"], "mistral/mistral-large-latest")
            self.assertEqual(fake.await_args.kwargs["model"], "mistral/mistral-large-latest")
            self.assertEqual(fake.await_args.kwargs["api_key"], new_key)
            self.assertNotIn(new_key, updated.text)

            # Explanation flow works with Mistral session (active key redacted)
            new_fake = AsyncMock(return_value=SimpleNamespace(choices=[
                SimpleNamespace(message=SimpleNamespace(content=f"Reasoning with {new_key}")),
            ]))
            with patch("litellm.acompletion", new_fake):
                explained = self.client.post(f"{self.path}/explanation")
                self.assertEqual(explained.status_code, 200, explained.text)
                self.assertEqual(explained.json(), {"text": "Reasoning with [redacted]"})
                self.assertNotIn(new_key, explained.text)

            # Register account and verify Mistral draft + saved profile persistence + removal without storing keys
            self.assertEqual(
                self.client.post("/api/account/register", json={"username": "mistral_user", "password": "test-password"}).status_code,
                201,
            )
            draft_gateway = AsyncMock(return_value=SimpleNamespace(choices=[
                SimpleNamespace(message=SimpleNamespace(content=json.dumps({
                    "brief": {"category": "laptop", "budget_try": 35_000, "preferences": ["Quiet fan"]},
                }))),
            ]))
            with patch("litellm.acompletion", draft_gateway):
                # Re-connect on newly registered account session
                self.assertEqual(
                    self.client.post(f"{BASE}/session", json={
                        "mode": "cloud", "provider": "mistral", "model": "mistral-small-latest", "api_key": new_key,
                    }).status_code,
                    200,
                )
                drafted = self.client.post(f"{BASE}/research", json={"request": "Quiet laptop under 35k TL"})
                self.assertEqual(drafted.status_code, 201, drafted.text)
                self.assertEqual(drafted.json()["brief"]["category"], "laptop")

            saved = self.client.post(f"{BASE}/profiles", json={
                "mode": "cloud", "provider": "mistral", "model": "mistral-small-latest",
            })
            self.assertEqual(saved.status_code, 201, saved.text)
            self.assertEqual(saved.json()[0]["provider"], "mistral")
            self.assertNotIn(TEST_KEY.encode(), self.accounts.path.read_bytes())
            self.assertNotIn(new_key.encode(), self.accounts.path.read_bytes())
            removed = self.client.post(f"{BASE}/profiles/remove", json={
                "mode": "cloud", "provider": "mistral", "model": "mistral-small-latest",
            })
            self.assertEqual(removed.status_code, 200, removed.text)
            self.assertEqual(removed.json(), [])

        # Graceful 429 rate-limit handling
        class FakeRateLimitError(Exception):
            status_code = 429

        with patch.dict("os.environ", {"LITELLM_LOCAL_MODEL_COST_MAP": "True"}), patch(
            "litellm.acompletion", AsyncMock(side_effect=FakeRateLimitError(f"Rate limit for {TEST_KEY}")),
        ):
            limited = self.client.post(f"{BASE}/session/test")
            self.assertEqual(limited.status_code, 429)
            self.assertIn("rate limit", limited.json()["detail"].lower())
            self.assertNotIn(TEST_KEY, limited.text)

        # Graceful 401 invalid-key rejection
        class FakeAuthError(Exception):
            status_code = 401

        with patch.dict("os.environ", {"LITELLM_LOCAL_MODEL_COST_MAP": "True"}), patch(
            "litellm.acompletion", AsyncMock(side_effect=FakeAuthError("bad key")),
        ):
            rejected = self.client.post(f"{BASE}/session", json={
                "mode": "cloud", "provider": "mistral", "model": "mistral-small-latest", "api_key": "bad-key",
            })
            self.assertEqual(rejected.status_code, 502)
            self.assertEqual(rejected.json()["detail"], "The model provider rejected the API key.")
            self.assertNotIn("bad-key", rejected.text)

        # Disconnect clears session key
        disconnected = self.client.delete(f"{BASE}/session")
        self.assertEqual(disconnected.status_code, 200)
        self.assertFalse(disconnected.json()["connected"])
        self.assertFalse(disconnected.json()["has_api_key"])

    def test_optional_model_id_defaults_cloud_and_autodetects_local(self) -> None:
        fake = AsyncMock(return_value=SimpleNamespace(choices=[
            SimpleNamespace(message=SimpleNamespace(content="OK")),
        ]))
        with patch.dict("os.environ", {"LITELLM_LOCAL_MODEL_COST_MAP": "True"}), patch("litellm.acompletion", fake):
            mistral_auto = self.client.post(f"{BASE}/session", json={
                "mode": "cloud", "provider": "mistral", "api_key": TEST_KEY,
            })
            self.assertEqual(mistral_auto.status_code, 200, mistral_auto.text)
            self.assertEqual(mistral_auto.json()["model"], "mistral-small-latest")
            self.assertEqual(fake.await_args.kwargs["model"], "mistral/mistral-small-latest")

            openrouter_auto = self.client.post(f"{BASE}/session", json={
                "mode": "cloud", "provider": "openrouter", "model": "", "api_key": TEST_KEY,
            })
            self.assertEqual(openrouter_auto.status_code, 200, openrouter_auto.text)
            self.assertEqual(openrouter_auto.json()["model"], "openrouter/auto")
            self.assertEqual(fake.await_args.kwargs["model"], "openrouter/openrouter/auto")

        # Local auto-detection via GET /v1/models (and fallback to "default" when absent)
        app = FastAPI()
        detected_calls: list[str] = []

        def auto_local_handler(request: httpx.Request) -> httpx.Response:
            detected_calls.append(f"{request.method} {request.url.path}")
            if request.url.path.endswith("/models"):
                return httpx.Response(200, json={"data": [{"id": "qwen2.5-14b-instruct"}]})
            return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})

        app.include_router(agent_model_router(
            self.store, self.accounts, gateway=ModelGateway(local_transport=httpx.MockTransport(auto_local_handler)),
        ))
        with TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 50000)) as local_client:
            connected = local_client.post(f"{BASE}/session", json={
                "mode": "local", "base_url": "http://localhost:11434",
            })
            self.assertEqual(connected.status_code, 200, connected.text)
            self.assertEqual(connected.json()["model"], "qwen2.5-14b-instruct")
            self.assertEqual(detected_calls, ["GET /v1/models", "POST /v1/chat/completions"])

        # Fallback to "default" when existing local mock returns Check the source for /models
        local_fallback = self.client.post(f"{BASE}/session", json={
            "mode": "local", "base_url": "http://localhost:11434", "model": None,
        })
        self.assertEqual(local_fallback.status_code, 200, local_fallback.text)
        self.assertEqual(local_fallback.json()["model"], "default")

        # Invalid explicit model ID is still rejected with 422
        invalid = self.client.post(f"{BASE}/session", json={
            "mode": "cloud", "provider": "mistral", "model": "../bad", "api_key": TEST_KEY,
        })
        self.assertEqual(invalid.status_code, 422)

        # Saving presets without specifying Model ID succeeds for both cloud and local
        self.assertEqual(
            self.client.post("/api/account/register", json={"username": "nomodel_user", "password": "test-password"}).status_code,
            201,
        )
        saved_cloud = self.client.post(f"{BASE}/profiles", json={"mode": "cloud", "provider": "mistral"})
        self.assertEqual(saved_cloud.status_code, 201, saved_cloud.text)
        self.assertEqual(saved_cloud.json()[0]["model"], "mistral-small-latest")
        saved_local = self.client.post(f"{BASE}/profiles", json={"mode": "local", "base_url": "http://localhost:11434"})
        self.assertEqual(saved_local.status_code, 201, saved_local.text)
        self.assertIsNone(saved_local.json()[0]["model"])

    def test_gemini_3_5_flash_lite_uses_v1beta_endpoint_and_handles_invalid_key(self) -> None:
        import litellm

        captured: list[tuple[str, str, dict]] = []

        async def gemini_handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content.decode("utf-8"))
            captured.append((request.method, str(request.url), body))
            if request.headers.get("x-goog-api-key") == "bad-gemini-key":
                return httpx.Response(400, json={
                    "error": {"code": 400, "message": "API key not valid. Please pass a valid API key.", "status": "INVALID_ARGUMENT"},
                })
            return httpx.Response(200, json={
                "candidates": [{"content": {"parts": [{"text": "OK"}], "role": "model"}, "finishReason": "STOP"}],
                "usageMetadata": {"promptTokenCount": 5, "candidatesTokenCount": 1, "totalTokenCount": 6},
            })

        async_client = litellm.AsyncHTTPHandler(concurrent_limit=10)
        async_client.client = httpx.AsyncClient(transport=httpx.MockTransport(gemini_handler))
        orig_acompletion = litellm.acompletion

        async def patched_acompletion(*args, **kwargs):
            kwargs["client"] = async_client
            return await orig_acompletion(*args, **kwargs)

        with patch.dict("os.environ", {"LITELLM_LOCAL_MODEL_COST_MAP": "True"}), patch("litellm.acompletion", side_effect=patched_acompletion):
            r_explicit = self.client.post(f"{BASE}/session", json={
                "mode": "cloud", "provider": "gemini", "model": "gemini-3.5-flash-lite", "api_key": TEST_KEY,
            })
            self.assertEqual(r_explicit.status_code, 200, r_explicit.text)
            self.assertEqual(r_explicit.json()["model"], "gemini-3.5-flash-lite")

            r_prefixed = self.client.post(f"{BASE}/session", json={
                "mode": "cloud", "provider": "gemini", "model": "models/gemini-3.5-flash-lite", "api_key": TEST_KEY,
            })
            self.assertEqual(r_prefixed.status_code, 200, r_prefixed.text)

            r_default = self.client.post(f"{BASE}/session", json={
                "mode": "cloud", "provider": "gemini", "api_key": TEST_KEY,
            })
            self.assertEqual(r_default.status_code, 200, r_default.text)
            self.assertEqual(r_default.json()["model"], "gemini-3.5-flash-lite")

            r_bad = self.client.post(f"{BASE}/session", json={
                "mode": "cloud", "provider": "gemini", "model": "gemini-3.5-flash-lite", "api_key": "bad-gemini-key",
            })
            self.assertEqual(r_bad.status_code, 502)
            self.assertEqual(r_bad.json()["detail"], "The model provider rejected the API key.")
            self.assertNotIn("bad-gemini-key", r_bad.text)

        self.assertEqual(len(captured), 4)
        for method, url, body in captured[:3]:
            self.assertEqual(method, "POST")
            self.assertEqual(url, "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent")
            self.assertEqual(body["generationConfig"]["max_output_tokens"], 256)
