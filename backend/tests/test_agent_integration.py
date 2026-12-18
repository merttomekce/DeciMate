import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from decimate_api.agents.contracts import PreferenceFinding
from decimate_api.decisions import complete_research
from decimate_api.main import create_app
from decimate_api.model_connection.gateway import ModelUnavailable
from decimate_api.preference_reviews import diverse_reviews
from decimate_api.research_models import Brief, Candidate, Evidence, Research, SourceDocument, now
from decimate_api.research_store import ResearchStore


class AgentIntegrationTest(TestCase):
    def test_review_selection_preserves_conflicting_sources(self) -> None:
        texts = ["Kurulum kolay ve iyi.", "Kurulum hızlı.", "Kurulum zor ve yavaş."]
        passages = [SourceDocument(model_code="TV-55", kind="review", mode="live",
                                   checked_at=now(), source_url=f"https://reviews.example/{i}", text=value)
                    for i, value in enumerate(texts)]
        from decimate_api.research_models import SourcePassage
        hits = [SourcePassage(id=str(i), document_id=str(i), candidate_id="tv-55", position=1,
                              **p.model_dump()) for i, p in enumerate(passages)]
        selected = diverse_reviews(hits, limit=2)
        self.assertEqual([p.text for p in selected], [texts[0], texts[2]])

    def setUp(self) -> None:
        directory = self.enterContext(TemporaryDirectory())
        self.database = Path(directory) / "research.sqlite3"
        self.gateway = self.enterContext(patch("decimate_api.model_connection.routes.ModelGateway"))
        self.gateway.return_value.complete = AsyncMock(return_value="Read the cited findings.")
        self.store = ResearchStore(self.database)
        self.addCleanup(self.store.close)

    def start(self, **specialists) -> TestClient:
        return self.enterContext(TestClient(
            create_app(self.database, specialists=specialists), base_url="http://127.0.0.1:8000",
        ))

    def seed(self, *, confirmed: bool = True, mode: str = "model") -> str:
        research = Research(
            request="TV for films", mode=mode, confirmed=confirmed,
            brief=Brief(category="television", budget_try=30_000, min_screen_inches=50, preferences=["Movies"]),
        )
        complete_research(research, [Candidate(id="tv-55", name="TV 55", model_code="TV-55", note="", evidence=[])])
        self.store.create(research)
        return research.id

    def price(self, **changes) -> Evidence:
        return Evidence(id="offer-1", field="price_try", value=28_000, mode="live", verification="verified",
                        source_label="Retailer", source_url="https://seller.example/tv-55", quote="28,000 TL",
                        checked_at=now()).model_copy(update=changes)

    def test_analysis_saves_evidence_and_explains_the_same_report(self) -> None:
        calls = []

        def specs(_, candidates):
            calls.append("specifications")
            return {candidates[0].id: [Evidence(
                id="spec-1", field="screen_inches", value=55, mode="live", verification="verified",
                source_label="Manufacturer", source_url="https://maker.example/tv-55", quote="55 inches", checked_at=now(),
            )]}

        def prices(_, candidates):
            calls.append("prices")
            return {candidates[0].id: [self.price()]}

        def experiences(_, candidates):
            calls.append("experiences")
            return [PreferenceFinding(id="finding-1", candidate_id=candidates[0].id, preference="Movies",
                                      summary="Strong contrast in the tested scene.",
                                      source_url="https://review.example/tv-55", checked_at=now())]

        client = self.start(specifications=specs, prices=prices, experiences=experiences)
        research_id = self.seed()
        path = f"/api/agent-model/research/{research_id}/analysis"
        self.assertEqual(client.get(path).json()["advice"]["pending_candidate_ids"], ["tv-55"])
        self.assertEqual(calls, [])
        self.assertEqual(client.post("/api/agent-model/session", json={
            "mode": "local", "base_url": "http://localhost:11434", "model": "test-model",
        }).status_code, 200)

        response = client.post(path, json={"explain": True})
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(calls, ["specifications", "prices", "experiences"])
        self.assertEqual(result["report"]["advice"]["eligible_candidate_ids"], ["tv-55"])
        self.assertEqual(result["report"]["advice"]["preference_findings"][0]["id"], "finding-1")
        self.assertEqual(result["research"]["candidates"][0]["status"], "active")
        self.assertEqual(result["research"]["history"][-1]["evidence_ids"], ["spec-1", "offer-1"])
        self.assertIsNone(result["research"]["selection"])
        self.assertEqual(result["explanation"], "Read the cited findings.")
        prompt = json.loads(self.gateway.return_value.complete.await_args.args[2])
        self.assertEqual(prompt, {"candidate_names": {"tv-55": "TV 55"}, **result["report"],
                                  "retrieved_sources": []})
        saved_path = f"/api/research/{research_id}"
        self.assertEqual(client.get(saved_path).json(), result["research"])
        self.assertEqual(client.get(f"{saved_path}/evidence/offer-1").json()["quote"], "28,000 TL")

    def test_scraper_reviews_reach_session_model_and_decision_report(self) -> None:
        client = self.start()
        rid = self.seed()
        research, revision = self.store.get(rid)
        pref = "Gece film izlerken karanlık sahnelerde detay görmek istiyorum."
        research.brief = Brief(category="television", budget_try=30_000, use_cases=[pref])
        research.candidates[0].evidence = [self.price()]
        quote = "Karanlık sahnelerde ayrıntılar belirgin."
        review = SourceDocument(model_code="TV-55", kind="review", mode="live", checked_at=now(),
                                source_url="https://reviews.example/tv#review-42", text=quote)
        self.assertTrue(self.store.save(research, revision, sources=[("tv-55", review)]))
        path = f"/api/agent-model/research/{rid}/analysis"
        response = client.post(path)
        self.assertEqual(response.json()["report"]["specialists"][0]["status"], "unavailable")

        session = client.post("/api/agent-model/session", json={
            "mode": "cloud", "provider": "gemini", "api_key": "dummy-session-key",
        })
        self.assertEqual(session.status_code, 200, session.text)
        self.gateway.return_value.complete.return_value = json.dumps({"selections": [{"number": 1, "quote": quote}]})
        report = client.post(path).json()["report"]
        finding, = report["advice"]["preference_findings"]
        passage, = [p for p in self.store.list_passages(rid, "", "TV-55") if p.kind == "review"]
        self.assertEqual((finding["passage_id"], finding["source_url"], finding["summary"], finding["preference"]),
                         (passage.id, str(review.source_url), quote, pref))
        connection, _, prompt = next(call.args for call in self.gateway.return_value.complete.await_args_list
                                     if '"preference"' in call.args[2])
        self.assertEqual(connection.provider, "gemini")
        self.assertEqual(json.loads(prompt), {"preference": pref, "reviews": {"1": quote}})
        async def review_model(_connection, system, _prompt, **_kwargs):
            if system.startswith("Group the product experiences"):
                return json.dumps({"themes": [{"label": "Karanlık sahneler", "positive": [1],
                                              "negative": [], "positive_summary": quote,
                                              "negative_summary": None}]})
            return json.dumps({"selections": [{"number": 1, "quote": quote}]})
        self.gateway.return_value.complete.side_effect = review_model
        summary = client.post(path).json()["review_summaries"]["tv-55"]
        self.assertEqual(summary["themes"][0]["positive"]["citations"][0]["id"], passage.id)
        self.gateway.return_value.complete.side_effect = None
        for selection in ({"number": 2, "quote": quote}, {"number": 1, "quote": "Invented"}):
            self.gateway.return_value.complete.return_value = json.dumps({"selections": [selection]})
            report = client.post(path).json()["report"]
            self.assertEqual(report["specialists"][0]["status"], "unavailable")
            self.assertFalse(report["advice"]["preference_findings"])
        self.gateway.return_value.complete.return_value = '{"selections":[]}'
        report = client.post(path).json()["report"]
        self.assertEqual(report["specialists"][0]["missing_review_evidence"],
                         [{"candidate_id": "tv-55", "preference": pref}])

    def test_general_passages_reach_price_and_specification_specialists(self) -> None:
        client = self.start()
        rid = self.seed()
        research, revision = self.store.get(rid)
        research.brief.preferences = []
        docs = [
            ("tv-55", SourceDocument(model_code="TV-55", kind="offer", mode="live", checked_at=now(),
                                     source_url="https://shop.example/tv", text="Fiyat 25.000 TL")),
            ("tv-55", SourceDocument(model_code="TV-55", kind="specification", mode="live", checked_at=now(),
                                     source_url="https://maker.example/tv", text="Ekran boyutu 55 inç")),
        ]
        self.assertTrue(self.store.save(research, revision, sources=docs))
        result = client.post(f"/api/agent-model/research/{rid}/analysis")
        self.assertEqual(result.status_code, 200, result.text)
        report = result.json()["report"]
        self.assertEqual([item["name"] for item in report["specialists"]], ["specifications", "prices"])
        saved, _ = self.store.get(rid)
        extracted = {item.field: item for item in saved.candidates[0].evidence}
        self.assertEqual((extracted["screen_inches"].value, extracted["price_try"].value), (55, 25000))
        self.assertEqual({item.verification for item in extracted.values()}, {"unverified"})
        self.assertEqual(report["compatibility"][0]["status"], "pending")

    def test_temporary_failure_and_model_error_keep_deterministic_report(self) -> None:
        def prices(*_):
            raise TimeoutError

        client = self.start(prices=prices)
        draft = self.seed(confirmed=False)
        analysis = lambda id_: f"/api/agent-model/research/{id_}/analysis"
        self.assertEqual(client.post(analysis(draft)).json()["report"]["status"], "awaiting_confirmation")
        demo = self.seed(mode="demo")
        self.assertEqual(client.post(analysis(demo)).json()["report"]["specialists"], [])
        research_id = self.seed()
        self.assertEqual(client.post("/api/agent-model/session", json={
            "mode": "local", "base_url": "http://localhost:11434", "model": "test-model",
        }).status_code, 200)
        self.gateway.return_value.complete.side_effect = ModelUnavailable
        response = client.post(analysis(research_id), json={"explain": True})
        self.assertEqual(response.status_code, 200, response.text)
        run = response.json()
        self.assertEqual(run["report"]["specialists"], [
            {"name": "prices", "status": "unavailable", "candidate_ids": ["tv-55"]},
        ])
        self.assertEqual(run["report"]["advice"]["pending_candidate_ids"], ["tv-55"])
        self.assertIsNone(run["explanation"])
        self.assertIn("could not respond", run["explanation_error"])
        self.assertEqual(self.store.get(research_id)[1], 1)

    def test_invalid_evidence_is_not_saved(self) -> None:
        client = self.start(prices=lambda _, candidates: {candidates[0].id: [self.price(source_url=None)]})
        research_id = self.seed()
        response = client.post(f"/api/agent-model/research/{research_id}/analysis")
        self.assertEqual(response.status_code, 502, response.text)
        self.assertEqual(self.store.get(research_id)[0].candidates[0].evidence, [])

    def test_in_flight_analysis_cannot_overwrite_a_newer_brief(self) -> None:
        def prices(_, candidates):
            changed, revision = self.store.get(research_id)
            changed.brief.budget_try = 27_000
            self.assertTrue(self.store.save(changed, revision))
            return {candidates[0].id: [self.price()]}

        client = self.start(prices=prices)
        research_id = self.seed()
        response = client.post(f"/api/agent-model/research/{research_id}/analysis")
        self.assertEqual(response.status_code, 409, response.text)
        saved, _ = self.store.get(research_id)
        self.assertEqual(saved.brief.budget_try, 27_000)
        self.assertEqual(saved.candidates[0].evidence, [])
