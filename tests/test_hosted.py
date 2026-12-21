import json
import os
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from api.hosted import app, CLOUD_ENDPOINTS, source_signature, evidence_signature
from api.demo import FixtureCatalog, complete_research, Research, Brief

KEY = "test-only-key-123456789"


class HostedTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"DECIMATE_HOSTED_SOURCE_SECRET": "test-only-secret-with-at-least-32-chars"}))
        self.client = TestClient(app, headers={"x-decimate-client": "workspace"})

    def test_hosted_sources_preserve_over_100_documents_and_reject_tampering(self):
        from backend.decimate_api.research_models import Candidate, Evidence, SourceDocument, now

        state = Research(request="TV", mode="model", confirmed=True, brief=Brief(category="television"),
                         candidates=[Candidate(id="tv", name="TV", model_code="TV-55", note="", evidence=[])])
        docs = [("tv", SourceDocument(model_code="TV-55", kind="review", mode="live",
                                      checked_at=now(), source_url=f"https://shop.example/review/{i}",
                                      text=f"Review number {i}")) for i in range(105)]

        async def no_discovery(*_args, on_progress=None):
            return None

        with patch("api.hosted.DiscoveryCoordinator._execute_job", new=no_discovery):
            response = self.send("discover", research=state.model_dump(mode="json"),
                                 reviews=[(cid, doc.model_dump(mode="json")) for cid, doc in docs],
                                 reviews_signature=source_signature(state.id, docs))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(len(response.json()["reviews"]), 105)
        self.assertEqual(response.json()["reviews_signature"],
                         source_signature(state.id, [(cid, SourceDocument.model_validate(doc))
                                                     for cid, doc in response.json()["reviews"]]))
        tampered = self.send("analysis", research=state.model_dump(mode="json"),
                             reviews=[("tv", docs[0][1].model_copy(update={"text": "Invented"}).model_dump(mode="json"))],
                             reviews_signature=source_signature(state.id, docs))
        self.assertEqual(tampered.status_code, 422)
        forged = state.model_copy(deep=True)
        forged.candidates[0].evidence.append(Evidence(
            id="fake", field="price_try", value=1, mode="live", verification="verified",
            source_label="Shop", source_url="https://shop.example/fake", checked_at=now()))
        forged_response = self.send("analysis", research=forged.model_dump(mode="json"),
                                    state_signature=response.json()["state_signature"])
        self.assertEqual(forged_response.status_code, 422)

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

    def test_rating_only_lookup_preserves_signed_evidence_without_analyzing_stars(self):
        from backend.decimate_api.research_models import Candidate, SourceDocument, now

        state = Research(request="TV", mode="model", confirmed=True, researched=True,
                         brief=Brief(category="television"),
                         candidates=[Candidate(id="tv", name="LG TV", model_code="TV-55", note="", evidence=[],
                                               average_review_rating=4.7, review_count=120)])
        docs = [("tv", SourceDocument(model_code="TV-55", kind="rating", mode="live", checked_at=now(),
                                      source_url="https://shop.example/product", text="Average rating: 4.7/5 (120 ratings)"))]
        args = dict(research=state.model_dump(mode="json"), payload={"turn_count": 0, "answer": "TV-55 yorumları?"},
                    reviews=[(cid, doc.model_dump(mode="json")) for cid, doc in docs],
                    reviews_signature=source_signature(state.id, docs))
        answers = ['{"intent":"reviews","candidate_ids":["tv"]}']
        lookup = self.send("needs-reply", answers=answers, **args)
        self.assertEqual(lookup.status_code, 200, lookup.text)
        prompt = json.loads(lookup.json()["call"]["prompt"])
        rating, = prompt["retrieved_sources"]
        self.assertEqual(rating["kind"], "rating")
        answers.append(json.dumps({"intent":"advice", "response":"4.7/5. Yazılı yorum bulunamadı.",
                                   "source_ids":[rating["passage_id"]]}))
        response = self.send("needs-reply", answers=answers, **args)
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(data["reviews_signature"], args["reviews_signature"])
        product = data["value"]["candidates"][0]
        self.assertIsNone(product["review_summary"])
        self.assertIsNone(product["overall_review_sentiment"])
        self.assertIn("https://shop.example/product", data["value"]["needs_turns"][-1]["response"])

    def test_browser_review_lookup_keeps_new_passages_between_model_calls(self):
        from backend.decimate_api.research_models import Candidate, SourceDocument, now

        tv = Candidate(id="tv", name="LG TV", model_code="TV-55", note="", evidence=[])
        state = Research(request="TV", mode="model", confirmed=True, researched=True,
                         brief=Brief(category="television"), candidates=[tv])
        doc = SourceDocument(model_code="TV-55", kind="review", mode="live", checked_at=now(),
                             source_url="https://shop.example/product#A1", text="The sound is clear.")
        answers = ['{"intent":"reviews","candidate_ids":["tv"]}']
        args = dict(research=state.model_dump(mode="json"), payload={"turn_count": 0, "answer": "Reviews?"})
        with patch("backend.decimate_api.model_connection.routes.fetch_missing", return_value=[("tv", doc)]) as fetch:
            step = self.send("needs-reply", answers=answers, **args).json()
            self.assertEqual(step["reviews"][0][1]["text"], doc.text)
            args.update(reviews=step["reviews"], reviews_signature=step["reviews_signature"])
            answers.append(json.dumps({"products":[{"index":0, "overall_review_sentiment":"positive",
                                                      "review_summary":"Clear sound.", "confidence":0.8}]}))
            step = self.send("needs-reply", answers=answers, **args).json()
            passage = json.loads(step["call"]["prompt"])["retrieved_sources"][0]
            answers.append(json.dumps({"intent":"advice", "response":"Clear sound.",
                                       "source_ids":[passage["passage_id"]]}))
            result = self.send("needs-reply", answers=answers, **args).json()
            self.assertIn("Clear sound", result["value"]["candidates"][0]["review_summary"])
            self.assertIn("#A1", result["value"]["needs_turns"][-1]["response"])
            fetch.assert_awaited_once()

    def test_graph(self):
        state = Research(request="Laptop under 35000 TL", mode="model", confirmed=True,
                         brief=Brief(category="laptop", budget_try=35000))
        complete_research(state, FixtureCatalog().discover(state.brief))
        response = self.send("analysis", research=state.model_dump(mode="json"),
                             state_signature=evidence_signature(state))
        self.assertEqual(response.status_code, 200, response.text[:100])
        self.assertEqual(response.json()["value"]["report"]["status"], "ready")

    def test_deploy_search_falls_back_to_configured_web_search(self):
        from unittest.mock import AsyncMock
        from backend.decimate_api.model_connection.research import Source

        async def failed_scrape(coordinator, job_id, research_id, owner, connection, on_progress=None):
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
        self.assertEqual(response.json()["value"]["discovery_status"], "completed")
        self.assertEqual(response.json()["steps"][-1]["name"], "Web results")
        self.assertEqual(response.json()["reviews"][0][1]["kind"], "offer")
        self.assertEqual(response.json()["reviews"][0][1]["source_url"], "https://shop.example/tcl-55p7l")
        self.assertTrue(all(doc[1]["mode"] == "live" for doc in response.json()["reviews"]))
        self.assertEqual(response.json()["value"]["candidates"][0]["evidence"][0]["mode"], "live")

        async def specs_search(_brief, _source_mode):
            return [Source(url="https://shop.example/tcl-specs", text="TCL 55P7L ekran 55 inç")]

        specs = json.dumps({"candidates": [{"source_index": 0, "name": "TCL 55P7L",
                                    "model_code": "55P7L", "screen_inches": {"value": 55, "quote": "55 inç"}}]})
        with patch("api.hosted.DiscoveryCoordinator._execute_job", new=failed_scrape), \
             patch("api.hosted.build_discovery", return_value=specs_search):
            spec_response = self.send("discover", research=state.model_dump(mode="json"), answers=[specs])
        self.assertEqual(spec_response.status_code, 200, spec_response.text)
        self.assertTrue(spec_response.json()["reviews"])
        self.assertEqual({doc[1]["kind"] for doc in spec_response.json()["reviews"]}, {"specification"})

    @patch("backend.decimate_api.scraping.engine.get_adapter")
    def test_discovery(self, adapter):
        from datetime import datetime, timezone
        from unittest.mock import AsyncMock
        from backend.decimate_api.scraping.adapters.akakce import AkakceAdapter
        from backend.decimate_api.scraping.models import RawProductListing, RawOffer, RawSpec

        url = "https://www.akakce.com/laptop/example.html"
        listing = RawProductListing(source_key="akakce", source_name="Akakce", name="Example Laptop",
                                    url=url, page_url=url, retrieved_at=datetime.now(timezone.utc),
                                    specs=[RawSpec(label="Tazeleme Oranı", value="120 Hz")],
                                    offers=[RawOffer(price=24000, url=url)])
        adapter.return_value = AkakceAdapter()
        adapter.return_value.discover = AsyncMock(return_value=([listing], []))
        state = Research(request="Laptop under 35000 TL", mode="model", confirmed=True,
                         brief=Brief(category="laptop", budget_try=35000))
        retry = self.send("discover", research=state.model_dump(mode="json"), answers=["truncated"])
        self.assertIn("call", retry.json())
        answers = ["truncated", '{"mappings":{"Tazeleme Oranı":"refresh_rate"}}']
        response = self.send("discover", research=state.model_dump(mode="json"), answers=answers)
        self.assertEqual(response.status_code, 200, response.text[:100])
        self.assertTrue(response.json()["value"]["candidates"])
        self.assertIn("ResearchPlanner", [s["name"] for s in response.json()["steps"]])
        self.assertIn({"name": "AttributeClassifier", "status": "completed"}, response.json()["steps"])
        failed = self.send("discover", research=state.model_dump(mode="json"), answers=["invalid", "invalid"])
        self.assertIn({"name": "AttributeClassifier", "status": "failed"}, failed.json()["steps"])
        self.assertTrue(failed.json()["value"]["candidates"])

        stream = self.client.post("/api/hosted", headers={"Accept": "application/x-ndjson"},
                                  json={"action": "discover", "research": state.model_dump(mode="json"),
                                        "answers": answers})
        self.assertTrue(stream.headers["content-type"].startswith("application/x-ndjson"))
        *events, final = [json.loads(line) for line in stream.iter_lines()]
        self.assertEqual(events[0]["current"], "Planning the search")
        self.assertTrue(any(e["current"].startswith("Checking ") for e in events))
        self.assertEqual(final["result"]["steps"], response.json()["steps"])
        for event in events:
            self.assertEqual(set(event), {"current", "steps"})
            for step in event["steps"]:
                self.assertEqual(set(step), {"name", "status"})

    def test_stream_respects_confirmation(self):
        result = self.client.post("/api/hosted", headers={"Accept": "application/x-ndjson"},
                                  json={"action": "discover"})
        self.assertEqual(list(result.json()), ["detail"])
