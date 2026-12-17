import json
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from api.hosted import app, CLOUD_ENDPOINTS
from api.demo import FixtureCatalog, complete_research, Research, Brief

KEY = "test-only-key-123456789"


class HostedTest(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app, headers={"x-decimate-client": "workspace"})

    def send(self, action, **kwargs):
        response = self.client.post("/api/hosted", json={"action": action, **kwargs})
        self.assertNotIn(KEY, response.text)
        return response

    @patch("httpx.AsyncClient.post")
    def test_providers(self, post):
        for provider, base in CLOUD_ENDPOINTS.items():
            with self.subTest(provider=provider):
                text = json.dumps({"status": "OK", "echo": KEY})
                data = ({"content": [{"type": "text", "text": text}]} if provider == "anthropic"
                        else {"choices": [{"message": {"content": text}}]})
                post.return_value = httpx.Response(200, json=data, request=httpx.Request("POST", base))
                result = self.send("vision", cloud=dict(mode="cloud", provider=provider, api_key=KEY, model="test"),
                                   payload={"photo": "YWJj"})
                self.assertEqual(result.status_code, 200, result.text)
                self.assertEqual(json.loads(result.json()["value"])["status"], "OK")
                self.assertTrue(post.call_args.args[0].startswith(base + "/"))
                self.assertIn(KEY, str(post.call_args.kwargs["headers"]))
                self.assertIn("YWJj", str(post.call_args.kwargs["json"]))

    @patch("httpx.AsyncClient.post")
    def test_errors(self, post):
        cloud = dict(mode="cloud", provider="openai", api_key=KEY)
        for code in [401, 429]:
            post.return_value = httpx.Response(code, text=KEY, request=httpx.Request("POST", "https://example.org"))
            self.assertEqual(self.send("test", cloud=cloud).status_code, code)
        self.assertEqual(self.send("test", cloud={**cloud, "provider": KEY}).status_code, 422)
        self.assertIn("call", self.send("test").json())

    def test_local_draft_and_confirmation_gate(self):
        payload = {"request": "Looking for a laptop"}
        self.assertIn("call", self.send("draft", payload=payload).json())
        draft = self.send("draft", payload=payload, answers=['{"brief":{"category":"laptop"}}']).json()["value"]
        self.assertEqual(draft["mode"], "model")
        self.assertEqual(self.send("discover", research=draft).status_code, 409)

    def test_graph(self):
        state = Research(request="Laptop under 35000 TL", mode="model", confirmed=True,
                         brief=Brief(category="laptop", budget_try=35000))
        complete_research(state, FixtureCatalog().discover(state.brief))
        response = self.send("analysis", research=state.model_dump(mode="json"))
        self.assertEqual(response.status_code, 200, response.text[:100])
        self.assertEqual(response.json()["value"]["report"]["status"], "ready")

    def test_deploy_search_falls_back_to_configured_web_search(self):
        from unittest.mock import AsyncMock
        from backend.decimate_api.model_connection.research import Source

        async def failed_scrape(coordinator, job_id, research_id, owner, connection):
            state, revision = coordinator.store.get(research_id, owner)
            state.discovery_status = "failed"
            coordinator.store.save(state, revision, owner)

        async def search(_brief, _source_mode):
            return [Source(url="https://shop.example/tcl-55p7l", text="TCL 55P7L fiyat 30.949 TL")]

        state = Research(request="TCL TV", mode="model", confirmed=True,
                         brief=Brief(category="television"))
        extraction = json.dumps({"candidates": [{"source_index": 0, "name": "TCL 55P7L",
                                  "model_code": "55P7L", "price_try": {"value": 30949, "quote": "30.949 TL"}}]})
        with patch("api.hosted.DiscoveryCoordinator._execute_job", new=failed_scrape), \
             patch("api.hosted.build_discovery", return_value=search):
            response = self.send("discover", research=state.model_dump(mode="json"), answers=[extraction])
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["value"]["candidates"][0]["model_code"], "55P7L")
        self.assertEqual(response.json()["reviews"][0][1]["kind"], "offer")
        self.assertEqual(response.json()["reviews"][0][1]["source_url"], "https://shop.example/tcl-55p7l")

    @patch("backend.decimate_api.scraping.engine.get_adapter")
    def test_discovery(self, adapter):
        from datetime import datetime, timezone
        from unittest.mock import AsyncMock
        from backend.decimate_api.scraping.adapters.akakce import AkakceAdapter
        from backend.decimate_api.scraping.models import RawProductListing, RawOffer

        url = "https://www.akakce.com/laptop/example.html"
        listing = RawProductListing(source_key="akakce", source_name="Akakce", name="Example Laptop",
                                    url=url, page_url=url, retrieved_at=datetime.now(timezone.utc),
                                    offers=[RawOffer(price=24000, url=url)])
        adapter.return_value = AkakceAdapter()
        adapter.return_value.discover = AsyncMock(return_value=([listing], []))
        state = Research(request="Laptop under 35000 TL", mode="model", confirmed=True,
                         brief=Brief(category="laptop", budget_try=35000))
        response = self.send("discover", research=state.model_dump(mode="json"), answers=['{"mappings":[]}'])
        self.assertEqual(response.status_code, 200, response.text[:100])
        self.assertTrue(response.json()["value"]["candidates"])
        self.assertIn("ResearchPlanner", [s["name"] for s in response.json()["steps"]])
