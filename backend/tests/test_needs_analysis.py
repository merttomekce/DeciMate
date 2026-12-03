from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from fastapi.testclient import TestClient

from decimate_api.main import create_app


class NeedsAnalysisTest(TestCase):
    def setUp(self) -> None:
        directory = self.enterContext(TemporaryDirectory())
        self.client = self.enterContext(TestClient(create_app(Path(directory) / "research.db")))

    def draft(self, message: str) -> tuple[dict, str]:
        response = self.client.post("/api/research", json={"request": message})
        self.assertEqual(response.status_code, 201, response.text)
        draft = response.json()
        return draft, f"/api/research/{draft['id']}"

    def test_answers_continue_existing_draft_without_asking_for_known_values(self) -> None:
        draft, url = self.draft("Film ve PS5 için en az 50 inç televizyon arıyorum.")
        self.assertEqual(draft["needs_field"], "budget")
        self.assertEqual(self.client.post(url + "/run").status_code, 409)
        response = self.client.post(url + "/needs-reply", json={"turn_count": 0, "answer": "En fazla 35 bin. PS5 için."})
        self.assertEqual(response.status_code, 200, response.text)
        replied = response.json()
        self.assertEqual(replied["id"], draft["id"])
        self.assertEqual(replied["brief"]["budget_try"], 35_000)
        self.assertEqual(replied["brief"]["min_screen_inches"], 50)
        self.assertEqual(replied["brief"]["preferences"], ["Movies", "Gaming"])
        self.assertIsNone(replied["follow_up"])
        self.assertEqual(replied["needs_turns"][0]["answer"], "En fazla 35 bin. PS5 için.")
        self.assertEqual(self.client.get(url).json(), replied)
        self.assertEqual(self.client.post(url + "/needs-reply", json={"turn_count": 0, "answer": "40 bin"}).status_code, 409)
        self.assertEqual(self.client.put(url + "/brief", json=replied["brief"]).status_code, 200)
        self.assertIn("event: complete", self.client.post(url + "/run").text)

    def test_soft_budget_stays_a_preference_and_optional_answer_can_be_skipped(self) -> None:
        draft, url = self.draft("35 bin lira civarı bir laptop arıyorum.")
        self.assertIsNone(draft["brief"]["budget_try"])
        self.assertEqual(draft["brief"]["preferences"], ["Prefer a price around 35,000 TL"])
        reply = self.client.post(url + "/needs-reply", json={"turn_count": 0, "answer": None})
        self.assertEqual(reply.status_code, 200)
        self.assertIsNone(reply.json()["follow_up"])
        self.assertEqual(reply.json()["brief"], draft["brief"])

    def test_first_message_can_finish_analysis_without_extra_input(self) -> None:
        draft, _ = self.draft("En fazla 30.000 TL, en az 50 inç televizyon. Film izlemek için.")
        self.assertIsNone(draft["follow_up"])
        self.assertEqual(draft["needs_turns"], [])

    def test_unresolved_answer_does_not_repeat_the_same_question(self) -> None:
        draft, url = self.draft("En az 50 inç televizyon istiyorum.")
        self.assertEqual(draft["needs_field"], "budget")
        reply = self.client.post(url + "/needs-reply", json={"turn_count": 0, "answer": "Henüz karar vermedim."})
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertIsNone(reply.json()["follow_up"])
        self.assertIsNone(reply.json()["brief"]["budget_try"])

    def test_minimum_is_not_a_ceiling_and_conflicting_maximum_prompts_again(self) -> None:
        draft, url = self.draft("Minimum 20k TL budget ile en az 50 inç televizyon istiyorum.")
        self.assertEqual(draft["brief"]["min_budget_try"], 20_000)
        self.assertIsNone(draft["brief"]["budget_try"])
        self.assertIn("your minimum", draft["follow_up"])
        conflicting = self.client.post(url + "/needs-reply", json={"turn_count": 0, "answer": "En fazla 18 bin TL"}).json()
        self.assertIsNone(conflicting["brief"]["budget_try"])
        self.assertIn("maximum needs to be at least", conflicting["follow_up"])
        answered = self.client.post(url + "/needs-reply", json={"turn_count": 1, "answer": "30 bin TL"}).json()
        self.assertEqual(answered["brief"]["min_budget_try"], 20_000)
        self.assertEqual(answered["brief"]["budget_try"], 30_000)
        self.assertIsNone(answered["follow_up"])

    def test_price_range_controls_which_products_match(self) -> None:
        draft, url = self.draft("29–31 bin TL arası, en az 50 inç televizyon arıyorum.")
        self.assertEqual(draft["brief"]["min_budget_try"], 29_000)
        self.assertEqual(draft["brief"]["budget_try"], 31_000)
        self.assertIsNone(draft["follow_up"])
        self.assertEqual(self.client.put(url + "/brief", json=draft["brief"]).status_code, 200)
        self.assertIn("event: complete", self.client.post(url + "/run").text)
        candidates = {item["id"]: item for item in self.client.get(url).json()["candidates"]}
        self.assertEqual(candidates["frame-55"]["status"], "active")
        self.assertIn("below the 29,000 TL minimum", candidates["balanced-50"]["reason"])
        self.assertIn("exceeds the 31,000 TL limit", candidates["vista-55"]["reason"])
        self.assertEqual(candidates["archive-55"]["status"], "pending")

    def test_unsure_answer_requests_a_specific_clarification(self) -> None:
        draft, url = self.draft("A TV that is at least 50 inches.")
        response = self.client.post(url + "/needs-reply", json={"turn_count": 0, "answer": "something reasonable"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("What upper price", response.json()["follow_up"])
        self.assertNotEqual(draft["follow_up"], response.json()["follow_up"])
        skipped = self.client.post(url + "/needs-reply", json={"turn_count": 1, "answer": "no maximum"}).json()
        self.assertIsNone(skipped["follow_up"])
        self.assertIsNone(skipped["brief"]["budget_try"])
