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
from decimate_api.model_connection.sessions import COOKIE_NAME, ModelSessions
from decimate_api.research_adapters import DemoBriefInterpreter, FixtureCatalog
from decimate_api.research_models import Brief, Research
from decimate_api.research_routes import research_router
from decimate_api.research_store import ResearchStore

BASE = "/api/agent-model"
TEST_KEY = "dummy-key-never-persist"


class ModelConnectionTest(TestCase):
    def setUp(self) -> None:
        directory = self.enterContext(TemporaryDirectory())
        self.database = Path(directory) / "research.sqlite3"
        self.clock = 0.0
        self.sessions = ModelSessions(ttl_seconds=10, clock=lambda: self.clock)
        self.accounts = LocalAccounts(self.database.with_suffix(".accounts.sqlite3"))
        self.accounts.start()
        self.local_calls = []
        self.local_status = 200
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
        self.local_calls.append((str(request.url), request.headers.get("authorization"), json.loads(request.content)))
        if self.local_status != 200:
            return httpx.Response(self.local_status, json={"error": TEST_KEY})
        system = self.local_calls[-1][2]["messages"][0]["content"]
        content = next((value for prefix, value in self.model_responses.items() if system.startswith(prefix)), "Check the source.")
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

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
        self.model_responses["Turn the user's buying request"] = json.dumps({
            "brief": {"budget_try": 35_000},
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

        self.model_responses["Turn the user's buying request"] = json.dumps({"brief": {"budget_try": 35_000}})
        edited = self.client.post(model_path + "/needs-reply", json={"turn_count": 0, "answer": "Raise the budget to 35,000 TL."})
        self.assertEqual(edited.status_code, 200, edited.text)
        self.assertTrue(edited.json()["refresh_pending"])
        self.assertTrue(edited.json()["candidates"][0]["on_shortlist"])
        refreshed = self.client.post(model_path + "/run", json=sources)
        self.assertEqual(refreshed.status_code, 200, refreshed.text)
        self.assertFalse(refreshed.json()["refresh_pending"])
        self.assertEqual(len(refreshed.json()["candidates"]), 1)
        self.assertTrue(refreshed.json()["candidates"][0]["on_shortlist"])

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
