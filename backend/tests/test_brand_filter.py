import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from decimate_api.chat_controls import apply_brand_control
from decimate_api.compatibility import assess_compatibility
from decimate_api.decisions import complete_research, select_candidate
from decimate_api.model_connection.shopping_chat import shopping_context
from decimate_api.research_models import Brief, Requirement, Research, now
from decimate_api.research_store import ResearchStore
from decimate_api.scraping.engine import _candidate_to_domain
from decimate_api.scraping.models import RawOffer, RawProductListing, RawSpec
from decimate_api.scraping.normalize import normalize_listing


def television(brand, price=42000):
    url = f"https://store.example/{brand}/tv"
    item = RawProductListing(
        source_key="store", source_name="Store", page_url=url, url=url,
        brand=brand, name=f"{brand or 'Unknown'} 55C6K", retrieved_at=now(),
        specs=[RawSpec(label="Screen size", value="55 inches")],
        offers=[RawOffer(price=price)],
    )
    return _candidate_to_domain(normalize_listing(item, "store-id"))


def brand_rule(name="TCL", required=True):
    return Requirement(name="marka", value=name, required=required, comparison="at_least")


class BrandFilterTests(unittest.TestCase):
    def test_exclusive_switch_and_remove(self):
        state = Research(request="TV", confirmed=True, brief=Brief(category="television", budget_try=50000))
        tcl, lg, onvo, unknown, expensive = (television("TCL"), television("LG"), television("Onvo"),
                                            television(None), television("Samsung", 60000))
        complete_research(state, [tcl, lg, onvo, unknown, expensive])
        select_candidate(state, lg)
        self.assertTrue(apply_brand_control(state, "tcl marka dışındaki tüm seçenekleri eleyelim"))
        self.assertEqual([c.status for c in state.candidates],
                         ["active", "eliminated", "eliminated", "pending", "eliminated"])
        self.assertIsNone(state.selection)
        self.assertEqual(lg.evaluations[-1].source_urls, [lg.product_url])
        prompt = json.loads(shopping_context(state, "bana hangisi okey oyun için", None))
        self.assertEqual([c["id"] for c in prompt["products"]], [tcl.id])
        self.assertTrue(apply_brand_control(state, "Sadece LG olsun"))
        self.assertEqual([c.brand for c in state.candidates if c.status == "active"], ["LG"])
        self.assertTrue(apply_brand_control(state, "Marka fark etmez"))
        self.assertEqual([c.status for c in state.candidates], ["active"] * 4 + ["eliminated"])
        self.assertFalse(apply_brand_control(state, "Sadece TCL mi mantıklı?"))
        self.assertFalse(apply_brand_control(state, "TCL tercih ederim"))

    def test_saved_search_only_rechecks_exact_duplicate_limits(self):
        state = Research(request="TV", confirmed=True, researched=True, brief=Brief(
            category="television", budget_try=50000, min_screen_inches=50, requirements=[
                Requirement(name="screen_size", value="50 inches", comparison="at_least", required=True),
                Requirement(name="budget", value="50000 TRY", comparison="at_most", required=True),
                brand_rule("tcl"),
            ]), candidates=[television("TCL"), television("LG")])
        for c in state.candidates:
            c.attributes.clear()
            c.status = "pending"
        with TemporaryDirectory() as folder:
            store = ResearchStore(Path(folder) / "saved.db")
            try:
                store.start()
                store.create(state)
                restored, revision = store.get(state.id)
                self.assertEqual(revision, 1)
                self.assertEqual([c.status for c in restored.candidates], ["active", "eliminated"])
                self.assertEqual(restored.brief.requirements[-1].comparison, "match")
                self.assertEqual([e.requirement for e in restored.candidates[0].evaluations],
                                 ["Budget", "Screen size", "Brand"])
                restored.brief.requirements[0].value = "60 inches"
                self.assertEqual(assess_compatibility(restored.brief, restored.candidates[0]).status, "pending")
            finally:
                store.close()

    def test_preferences_and_disagreement(self):
        candidate = television("LG")
        preference = Brief(category="television", requirements=[brand_rule(required=False)])
        self.assertEqual(assess_compatibility(preference, candidate).status, "eligible")
        fact = next(a for a in candidate.attributes if a.key == "brand")
        candidate.attributes.append(fact.model_copy(update={"value": "Onvo", "id": "other"}))
        required = Brief(category="television", requirements=[brand_rule()])
        self.assertEqual(assess_compatibility(required, candidate).status, "pending")
        candidate.attributes = [fact.model_copy(update={"verification": "unverified"})]
        self.assertEqual(assess_compatibility(required, candidate).status, "pending")
