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

    def test_review_summary_cites_persisted_retrieval_passages(self) -> None:
        research = self.create("TV up to 30000 TL for movies")
        url = f"/api/research/{research['id']}"
        self.confirm(url, research["brief"])
        self.run_catalog(url)
        params = {"model_code": "VISTA-55"}
        summary = self.client.get(f"{url}/review-summary", params=params)
        self.assertEqual(summary.status_code, 200)
        self.assertEqual(summary.json()["review_count"], 2)
        found = self.client.get(f"{url}/passages/search", params=params | {"q": "Kurulumu", "kind": "review"})
        self.assertEqual(found.status_code, 200)
        theme = next(t for t in summary.json()["themes"] if t["label"] == "Kurulum")
        self.assertIn(found.json()[0], theme["positive"]["citations"])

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

    def test_shortlist_and_dismissal_are_reversible_without_verifying_pending_products(self) -> None:
        research = self.create("A TV under 35,000 TL, at least 50 inches.")
        url = f"/api/research/{research['id']}"
        self.confirm(url, research["brief"])
        self.run_catalog(url)

        def decision(candidate: str, action: str, reason: str | None = None) -> dict:
            response = self.client.post(url + f"/candidates/{candidate}/decision", json={"action": action, "reason": reason})
            self.assertEqual(response.status_code, 200, response.text)
            return next(item for item in response.json()["candidates"] if item["id"] == candidate)

        self.assertTrue(decision("vista-55", "shortlist")["on_shortlist"])
        pending = decision("unclear-50", "shortlist")
        self.assertTrue(pending["on_shortlist"])
        self.assertEqual(pending["status"], "pending")
        self.assertEqual(self.client.put(url + "/selection", json={"candidate_id": "unclear-50"}).status_code, 409)
        self.assertEqual(self.client.get("/api/research").json()[0]["shortlisted"], 2)
        self.assertEqual(self.client.put(url + "/selection", json={"candidate_id": "vista-55"}).status_code, 200)

        removed = decision("vista-55", "eliminate", "No longer considering this product.")
        self.assertTrue(removed["dismissed"])
        self.assertFalse(removed["on_shortlist"])
        self.assertIsNone(self.client.get(url).json()["selection"])
        restored = decision("vista-55", "undo")
        self.assertTrue(restored["on_shortlist"])
        self.assertFalse(restored["dismissed"])
        self.assertFalse(decision("vista-55", "undo")["on_shortlist"])
        self.assertEqual(self.client.get("/api/research").json()[0]["shortlisted"], 1)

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
