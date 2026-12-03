from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from fastapi.testclient import TestClient

from decimate_api.main import create_app


class ResearchTest(TestCase):
    def setUp(self) -> None:
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "research.db"
        self.client = self.enterContext(TestClient(create_app(self.database)))

    def create(self, message: str) -> dict:
        response = self.client.post("/api/research", json={"request": message})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def confirm(self, url: str, brief: dict) -> dict:
        response = self.client.put(f"{url}/brief", json=brief)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def run_catalog(self, url: str) -> dict:
        response = self.client.post(f"{url}/run")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("event: progress", response.text)
        self.assertIn("event: complete", response.text)
        return self.client.get(url).json()

    def test_fixture_review_citations_survive_restart_and_match_exact_variant(self) -> None:
        state = self.create("TV under 30,000 TL")
        url = f"/api/research/{state['id']}"
        self.confirm(url, state["brief"])
        self.run_catalog(url)

        def passages(client, model):
            response = client.get(f"{url}/passages", params={"model_code": model})
            self.assertEqual(response.status_code, 200)
            return response.json()

        large = passages(self.client, "VISTA-55")
        small = passages(self.client, "VISTA-50")
        response = self.client.get(f"{url}/review-summary", params={"model_code": "VISTA-55"})
        self.assertEqual(response.status_code, 200)
        summary = response.json()
        self.assertEqual(summary["review_count"], 2)
        setup = next(theme for theme in summary["themes"] if theme["label"] == "Kurulum")
        self.assertEqual(setup["positive"]["review_count"], 2)
        self.assertTrue(all(citation in large for citation in setup["positive"]["citations"]))
        self.assertEqual({row["text"] for row in large}, {
            "Kurulumu kolaydı.", "Karanlık sahnelerde ayrıntılar belirgin.", "Ayakları kolayca taktım.",
        })
        self.assertEqual(len({row["document_id"] for row in large}), 2)
        self.assertEqual(len(small), 2)
        self.assertEqual({row["model_code"] for row in small}, {"VISTA-50"})
        self.assertEqual(passages(self.client, "VISTA"), [])
        for row in large:
            self.assertEqual(row["mode"], "fixture")
            self.assertEqual(row["kind"], "review")
            self.assertTrue(row["source_url"].startswith("https://example.invalid/reviews/vista-55/"))
            self.assertTrue(row["checked_at"])
        with TestClient(create_app(self.database)) as reopened:
            self.assertEqual(passages(reopened, "VISTA-55"), large)
            params = {"model_code": "VISTA-55", "q": "KURULUMU KOLAYDI", "limit": 1}
            hits = reopened.get(f"{url}/passages/search", params=params).json()
            self.assertEqual(hits, [row for row in large if row["text"] == "Kurulumu kolaydı."])
            params["model_code"] = "VISTA-50"
            self.assertEqual(reopened.get(f"{url}/passages/search", params=params).json(), [])
            params["limit"] = 0
            self.assertEqual(reopened.get(f"{url}/passages/search", params=params).status_code, 422)

    def test_import_product_reviews_preserves_exact_model_and_review_url(self) -> None:
        state = self.create("TV under 30,000 TL")
        url = f"/api/research/{state['id']}"
        self.confirm(url, state["brief"])
        self.run_catalog(url)
        page = {"url": "https://example.invalid/product", "html": """
            <script type="application/ld+json">{"@graph":[
              {"@type":"Product","model":"VISTA-55","review":[{"@id":"#r1"},
                {"@type":"Review","reviewBody":"Without citation"}]},
              {"@id":"#r1","@type":"Review","reviewBody":"Kurulum kolay."},
              {"@type":"Product","model":"VISTA-50","review":{"@type":"Review",
               "url":"#r2","reviewBody":"Diğer model."}}]}</script>"""}
        endpoint = f"{url}/candidates/vista-55/review-pages"
        response = self.client.post(endpoint, json=page)
        self.assertEqual(response.json(), {"review_count": 1})
        result = self.client.get(f"{url}/passages", params={"model_code": "VISTA-55"}).json()
        imported = [row for row in result if row["mode"] == "manual"]
        self.assertEqual(len(imported), 1)
        self.assertEqual(imported[0]["text"], "Kurulum kolay.")
        self.assertEqual(imported[0]["source_url"], "https://example.invalid/product#r1")
        page["html"] = "<p>No structured reviews</p>"
        self.assertEqual(self.client.post(endpoint, json=page).status_code, 422)

    def test_tv_journey_preserves_evidence_and_decisions_across_restart(self) -> None:
        research = self.create("I want a TV, at least 50 inches, up to 30,000 TL for movies.")
        url = f"/api/research/{research['id']}"
        brief = research["brief"]
        self.assertEqual(brief["category"], "television")
        self.assertEqual(brief["budget_try"], 30_000)
        self.assertEqual(brief["min_screen_inches"], 50)
        self.assertIn("Movies", brief["preferences"])
        self.assertEqual(self.client.post(f"{url}/run").status_code, 409)
        self.confirm(url, brief)

        research = self.run_catalog(url)
        candidates = {item["id"]: item for item in research["candidates"]}
        self.assertEqual(len(candidates), 6)
        self.assertEqual(candidates["vista-55"]["failed_constraints"], ["budget"])
        self.assertEqual(candidates["compact-43"]["failed_constraints"], ["screen"])
        self.assertEqual(candidates["unclear-50"]["status"], "pending")
        self.assertEqual(candidates["archive-55"]["status"], "pending")
        evidence = candidates["vista-55"]["evidence"][0]
        self.assertEqual(evidence["mode"], "fixture")
        self.assertTrue(evidence["checked_at"])
        self.assertEqual(self.client.get(f"{url}/evidence/{evidence['id']}").json(), evidence)

        brief["budget_try"] = 35_000
        research = self.confirm(url, brief)
        updated = {item["id"]: item for item in research["candidates"]}
        self.assertEqual(updated["vista-55"]["status"], "active")
        self.assertEqual(updated["compact-43"], candidates["compact-43"])
        self.assertEqual(updated["archive-55"]["status"], "pending")

        response = self.client.post(
            f"{url}/candidates/vista-55/decision",
            json={"action": "eliminate", "reason": "Prefer a smaller TV."},
        )
        self.assertEqual(response.status_code, 200, response.text)
        eliminated = response.json()
        decision = eliminated["history"][-1]
        self.assertEqual(decision["kind"], "user_eliminated")
        self.assertEqual(eliminated["candidates"][0]["status"], "eliminated")
        undo = self.client.post(
            f"{url}/candidates/vista-55/decision", json={"action": "undo"}
        )
        self.assertEqual(undo.status_code, 200, undo.text)
        self.assertEqual(undo.json()["history"][-1]["reverses"], decision["id"])
        self.assertEqual(undo.json()["candidates"][0]["status"], "active")
        final = self.client.put(f"{url}/selection", json={"candidate_id": "vista-55"})
        self.assertEqual(final.status_code, 200, final.text)
        self.assertEqual(final.json()["selection"], "vista-55")
        self.assertEqual(self.client.post(f"{url}/run").status_code, 409)

        with TestClient(create_app(self.database)) as restarted:
            self.assertEqual(restarted.get(url).json(), final.json())
            self.assertEqual(restarted.get("/api/research").json()[0]["id"], research["id"])

    def test_turkish_laptop_request_uses_another_catalog(self) -> None:
        research = self.create("35.000 TL bütçeli, taşınabilir bir dizüstü arıyorum.")
        url = f"/api/research/{research['id']}"
        self.assertEqual(research["brief"]["category"], "laptop")
        self.assertEqual(research["brief"]["budget_try"], 35_000)
        self.confirm(url, research["brief"])
        self.assertEqual(self.run_catalog(url)["candidates"][0]["id"], "travel-14")

    def test_manual_evidence_requires_confirmation_and_preserves_its_source(self) -> None:
        research = self.create("I need a television under 30,000 TL.")
        url = f"/api/research/{research['id']}"
        payload = {
            "name": "My candidate",
            "model_code": "MODEL-55",
            "source_url": "https://example.com/product",
            "price_try": 32_000,
            "screen_inches": 55,
        }
        self.assertEqual(self.client.post(f"{url}/candidates", json=payload).status_code, 409)
        self.confirm(url, research["brief"])

        rejected = {**payload, "source_url": "file:///etc/hosts"}
        self.assertEqual(self.client.post(f"{url}/candidates", json=rejected).status_code, 422)

        unchecked = self.client.post(f"{url}/candidates", json=payload)
        self.assertEqual(unchecked.status_code, 201, unchecked.text)
        record = unchecked.json()["candidates"][0]
        self.assertEqual(record["status"], "pending")
        self.assertEqual(record["evidence"][0]["verification"], "unverified")

        checked = self.client.post(f"{url}/candidates", json={**payload, "source_checked": True})
        self.assertEqual(checked.status_code, 201, checked.text)
        record = checked.json()["candidates"][1]
        self.assertEqual(record["model_code"], "MODEL-55")
        self.assertEqual(record["failed_constraints"], ["budget"])
        self.assertEqual(record["evidence"][0]["mode"], "manual")
        self.assertEqual(record["evidence"][0]["source_url"], payload["source_url"])
        self.assertEqual(self.run_catalog(url)["candidates"][1], record)
