from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from datetime import date
from decimal import Decimal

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

    @patch("decimate_api.currency._rates", return_value=(date(2026, 12, 15), {"TRY": Decimal(50), "USD": Decimal(1)}))
    def test_english_second_hand_request_preserves_laptop_budget(self, _rates):
        draft, url = self.draft("i am looking for a laptop with budget of 3000 dollars")
        self.assertEqual(draft["brief"]["budget_try"], 150000)
        initial = self.client.put(url + "/brief", json=draft["brief"]).json()
        for i, (message, source) in enumerate([
            ("can you look for second hand options", "used"),
            ("Could you also check second-hand listings?", "all"),
        ]):
            saved = self.client.post(url + "/needs-reply", json={"answer": message, "turn_count": i}).json()
            self.assertEqual(saved["result_source"], source)
            self.assertEqual(saved["brief"], initial["brief"])
            self.assertIsNone(saved["follow_up"])
            self.assertIn("no matching second-hand listings", saved["needs_turns"][-1]["response"])

    def test_source_switch_and_cancel_do_not_loop_or_edit_needs(self):
        draft, url = self.draft("TV under 30000 TL")
        initial = self.client.put(url + "/brief", json=draft["brief"]).json()
        for i, (message, source) in enumerate([
            ("Fikrimi değiştirdim.", "all"), ("Bir şeyi değiştirmek istemiyorum.", "all"),
            ("sadece 2. el", "used"), ("ikinci el de bakalım", "all"),
            ("sadece sıfır", "other"), ("değişiklik istemiyorum", "other"), ("tamam", "other"),
        ]):
            saved = self.client.post(url + "/needs-reply", json={"answer": message, "turn_count": i}).json()
            self.assertEqual(saved["result_source"], source)
            self.assertEqual(saved["brief_version"], initial["brief_version"])
            self.assertEqual(saved["brief"], initial["brief"])
            if i:
                self.assertIsNone(saved["follow_up"])
                self.assertTrue(saved["needs_turns"][-1]["response"])

    def test_bilingual_purchase_intent_and_mixed_updates(self):
        draft, url = self.draft("İkinci el bir laptop almak istiyorum, bütçem 30000 TL")
        self.assertEqual(draft["result_source"], "used")
        self.client.put(url + "/brief", json=draft["brief"])
        cases = [
            ("I would rather buy a pre-owned one.", "used"),
            ("İkinci el de olabilir", "all"),
            ("Kullanılmış bir tane satın almak istiyorum", "used"),
            ("I don't want second hand products", "other"),
            ("I'm open to used laptops too", "all"),
            ("2.el almak istemiyorum", "other"),
            ("I'd like to buy used", "used"),
            ("Sıfır ya da ikinci el fark etmez", "all"),
            ("Sadece 2. el bak, bütçemi 35000 TL yap", "used"),
        ]
        for i, (message, source) in enumerate(cases):
            saved = self.client.post(url + "/needs-reply", json={"answer": message, "turn_count": i}).json()
            self.assertEqual(saved["result_source"], source, message)
            self.assertIsNone(saved["follow_up"], message)
            self.assertNotIn("identify a new requirement", saved["needs_turns"][-1]["response"], message)
            self.assertEqual(saved["brief"]["budget_try"], 35000 if i == len(cases) - 1 else 30000)

    @patch("decimate_api.currency._rates", return_value=(date(2026, 12, 15), {
        "TRY": Decimal(50), "USD": Decimal(2), "EUR": Decimal(1), "GBP": Decimal("0.8"),
    }))
    def test_foreign_budget_draft_range_and_follow_up(self, rates):
        draft, url = self.draft("Sadece ikinci el laptop, 500-800 dolar")
        self.assertEqual(draft["result_source"], "used")
        self.assertEqual(draft["brief"]["min_budget_try"], 12500)
        self.assertEqual(draft["brief"]["budget_try"], 20000)
        self.assertIn("USD", draft["budget_conversion"])
        self.assertIn("2026-12-15", draft["budget_conversion"])
        self.assertIsNone(draft["follow_up"])
        draft, url = self.draft("Laptop")
        self.assertIn("EUR", draft["follow_up"])
        answer = self.client.post(url + "/needs-reply", json={"answer": "€700", "turn_count": 0}).json()
        self.assertEqual(answer["brief"]["budget_try"], 35000)
        self.assertIsNone(answer["follow_up"])
        self.client.put(url + "/brief", json=answer["brief"])
        changed = self.client.post(url + "/needs-reply", json={"answer": "£600", "turn_count": 1}).json()
        self.assertEqual(changed["brief"]["budget_try"], 37500)
        self.assertIn("GBP", changed["budget_conversion"])
        self.assertEqual(rates.call_count, 3)

    @patch("decimate_api.currency._rates", side_effect=ValueError)
    def test_rate_failure_asks_for_retry_and_does_not_assume_lira(self, _rates):
        draft, url = self.draft("Laptop under $900")
        self.assertIsNone(draft["brief"]["budget_try"])
        self.assertEqual(draft["needs_field"], "budget")
        self.assertIn("convert", draft["follow_up"])
        fixed = self.client.post(url + "/needs-reply", json={"answer": "30000 TL", "turn_count": 0}).json()
        self.assertEqual(fixed["brief"]["budget_try"], 30000)
        self.assertIsNone(fixed["follow_up"])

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

    def test_soft_budget_can_start_research_without_a_hard_ceiling(self) -> None:
        draft, _ = self.draft("35 bin lira civarı bir laptop arıyorum.")
        self.assertIsNone(draft["brief"]["budget_try"])
        self.assertEqual(draft["brief"]["preferences"], ["Prefer a price around 35,000 TL"])
        self.assertIsNone(draft["follow_up"])

    def test_first_message_can_finish_analysis_without_extra_input(self) -> None:
        draft, _ = self.draft("En fazla 30.000 TL, en az 50 inç televizyon. Film izlemek için.")
        self.assertIsNone(draft["follow_up"])
        self.assertEqual(draft["needs_turns"], [])

    def test_unlimited_oled_request_keeps_panel_requirement_without_asking_for_budget(self) -> None:
        draft, _ = self.draft("need a tv oled no price limit best experience")
        self.assertIsNone(draft["brief"]["budget_try"])
        self.assertIsNone(draft["follow_up"])
        self.assertIn(
            {"name": "Panel technology", "value": "OLED", "required": True, "comparison": "match"},
            draft["brief"]["requirements"],
        )

    def test_offline_advice_uses_saved_candidates_without_changing_the_brief(self) -> None:
        draft, url = self.draft("TV for movies under 30,000 TL, at least 50 inches.")
        self.assertEqual(self.client.put(url + "/brief", json=draft["brief"]).status_code, 200)
        self.assertIn("event: complete", self.client.post(url + "/run").text)
        original = self.client.get(url).json()
        reply = self.client.post(url + "/needs-reply", json={"turn_count": 0, "answer": "which best for me?"})
        self.assertEqual(reply.status_code, 200, reply.text)
        research = reply.json()
        self.assertEqual(research["brief"], original["brief"])
        self.assertEqual(research["history"], original["history"])
        self.assertIsNone(research["selection"])
        self.assertIsNone(research["follow_up"])
        self.assertIn("Frame 55", research["needs_turns"][-1]["response"])
        self.assertIn("Balanced 50", research["needs_turns"][-1]["response"])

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

    def test_optional_details_are_captured_without_asking_for_other_specs(self) -> None:
        draft, url = self.draft(
            "35.000 TL bütçeyle film için siyah televizyon; genişliği en fazla 118 cm olmalı; HDMI: 2.1",
        )
        self.assertIsNone(draft["follow_up"])
        self.assertIsNone(draft["brief"]["min_screen_inches"])
        self.assertEqual(draft["brief"]["use_cases"], ["Movies"])
        needs = {need["name"]: need for need in draft["brief"]["requirements"]}
        self.assertEqual(needs["Color"]["value"], "siyah")
        self.assertFalse(needs["Color"]["required"])
        self.assertEqual(needs["Width"], {"name": "Width", "value": "118 cm", "required": True, "comparison": "at_most"})
        self.assertEqual(needs["HDMI"]["value"], "2.1")
        self.assertEqual(self.client.put(url + "/brief", json=draft["brief"]).status_code, 200)
        self.assertIn("event: complete", self.client.post(url + "/run").text)
        candidates = {item["id"]: item for item in self.client.get(url).json()["candidates"]}
        self.assertEqual(candidates["vista-55"]["failed_constraints"], ["requirements"])
        self.assertEqual(candidates["balanced-50"]["status"], "active")
        self.assertIn("Color: siyah", candidates["balanced-50"]["preference_matches"])
        self.assertIn("Movies", candidates["balanced-50"]["preference_matches"])
        self.assertEqual(candidates["unclear-50"]["status"], "pending")

    def test_chat_revision_and_editor_recheck_saved_candidates_in_same_session(self) -> None:
        draft, url = self.draft("30 bin TL bütçeyle siyah televizyon; genişlik en fazla 118 cm.")
        initial = self.client.put(url + "/brief", json=draft["brief"]).json()
        self.assertIn("event: complete", self.client.post(url + "/run").text)
        self.assertEqual(self.client.post(url + "/candidates/balanced-50/decision", json={"action": "shortlist"}).status_code, 200)
        response = self.client.post(url + "/needs-reply", json={
            "turn_count": 0, "brief_version": initial["brief_version"], "answer": "Fikrimi değiştirdim.",
        })
        self.assertEqual(response.status_code, 200, response.text)
        pending = response.json()
        self.assertEqual(pending["needs_field"], "revision")
        self.assertTrue(pending["confirmed"])
        response = self.client.post(url + "/needs-reply", json={
            "turn_count": 1, "brief_version": pending["brief_version"],
            "answer": "Bütçemi 35 bine çıkar. Siyah yerine beyaz. Genişlik en fazla 125 cm.",
        })
        self.assertEqual(response.status_code, 200, response.text)
        updated = response.json()
        self.assertEqual(updated["id"], draft["id"])
        self.assertIsNone(updated["follow_up"])
        self.assertEqual(updated["brief"]["budget_try"], 35_000)
        self.assertEqual(updated["needs_turns"][-1]["response"], "I’ve updated your requirements and checked your saved results against them.")
        candidates = {item["id"]: item for item in updated["candidates"]}
        self.assertTrue(candidates["balanced-50"]["on_shortlist"])
        self.assertEqual(candidates["frame-55"]["status"], "active")
        self.assertIn("Color: beyaz", candidates["frame-55"]["preference_matches"])
        edited = {**updated["brief"], "budget_try": 28_000}
        self.assertEqual(self.client.put(url + "/brief", params={"version": initial["brief_version"]}, json=edited).status_code, 409)
        response = self.client.put(url + "/brief", params={"version": updated["brief_version"]}, json=edited)
        self.assertEqual(response.status_code, 200, response.text)
        products = {item["id"]: item for item in response.json()["candidates"]}
        self.assertTrue(products["balanced-50"]["on_shortlist"])
        self.assertEqual(products["frame-55"]["status"], "eliminated")
        self.assertEqual(self.client.get(url).json(), response.json())
