import json
from pathlib import Path
from sqlite3 import connect
from tempfile import TemporaryDirectory
from unittest import TestCase

from decimate_api.decisions import complete_research, confirm_brief
from decimate_api.research_adapters import FixtureCatalog
from decimate_api.research_models import Brief, Evidence, Research, now
from decimate_api.research_store import ResearchStore


class ResearchStoreTest(TestCase):
    def test_upgrades_existing_snapshot_and_preserves_confirmed_brief_history(self) -> None:
        directory = self.enterContext(TemporaryDirectory())
        path = Path(directory) / "research.db"
        initial_brief = Brief(category="television", min_screen_inches=50, budget_try=30_000)
        research = Research(request="TV for movies", brief=initial_brief)
        confirm_brief(research, initial_brief)
        initial_confirmation = research.history[0]
        database = connect(path)
        try:
            with database:
                database.execute(
                    "CREATE TABLE research (id VARCHAR PRIMARY KEY, revision INTEGER NOT NULL, "
                    "updated_at DATETIME NOT NULL, snapshot JSON NOT NULL)"
                )
                database.execute(
                    "INSERT INTO research VALUES (?, ?, ?, ?)",
                    (research.id, 2, now().isoformat(), json.dumps(research.model_dump(mode="json"))),
                )
        finally:
            database.close()

        store = ResearchStore(path)
        self.addCleanup(store.close)
        store.start()
        store.start()
        self.assertEqual(store.get(research.id), (research, 2))
        self.assertEqual(store.list_brief_revisions(research.id), [initial_confirmation])

        competing = research.model_copy(deep=True)
        confirm_brief(research, initial_brief.model_copy(update={"budget_try": 35_000}))
        confirm_brief(competing, initial_brief.model_copy(update={"budget_try": 40_000}))
        self.assertTrue(store.save(research, 2))
        self.assertFalse(store.save(competing, 2))
        self.assertEqual(store.get(research.id), (research, 3))
        self.assertEqual(store.list_brief_revisions(research.id), research.history)

    def test_v3_guest_evidence_remains_writable_after_ownership_migration(self) -> None:
        path = Path(self.enterContext(TemporaryDirectory())) / "research.db"
        store = ResearchStore(path)
        self.addCleanup(store.close)
        store.start()
        brief = Brief(category="television")
        research = Research(request="TV", brief=brief)
        confirm_brief(research, brief)
        complete_research(research, FixtureCatalog().discover(brief))
        store.create(research)
        store.close()
        with connect(path, autocommit=False) as db:
            db.execute("DROP INDEX ix_research_owner_updated")
            db.execute("ALTER TABLE research DROP COLUMN owner")
            db.execute("UPDATE research_evidence SET observation=json_remove(observation, '$.quote')")
            db.execute("PRAGMA user_version = 3")
        db.close()
        store.start()
        self.assertEqual(store.get(research.id), (research, 1))
        self.assertTrue(store.save(research, 1))
        self.assertIsNone(store.get(research.id, owner="another-account"))

    def test_version_two_upgrade_preserves_existing_research_without_fabricating_reviews(self) -> None:
        directory = self.enterContext(TemporaryDirectory())
        path = Path(directory) / "research.db"
        store = ResearchStore(path)
        self.addCleanup(store.close)
        store.start()
        brief = Brief(category="television")
        research = Research(request="TV", brief=brief)
        confirm_brief(research, brief)
        complete_research(research, FixtureCatalog().discover(brief))
        store.create(research)
        store.close()
        with connect(path, autocommit=False) as database:
            database.execute("DROP TABLE source_passage")
            database.execute("DROP TABLE source_document")
            database.execute("PRAGMA user_version = 2")
        database.close()

        store.start()
        self.assertEqual(store.get(research.id), (research, 1))
        self.assertEqual(store.list_passages(research.id, "VISTA-55"), [])

    def test_v1_backfill_and_offer_history_are_scoped_to_the_research(self) -> None:
        directory = self.enterContext(TemporaryDirectory())
        path = Path(directory) / "research.db"
        store = ResearchStore(path)
        self.addCleanup(store.close)
        store.start()

        brief = Brief(category="television", budget_try=30_000)
        research = Research(request="TV for movies", brief=brief)
        confirm_brief(research, brief)
        candidates = FixtureCatalog().discover(brief)
        candidates[0].model_code = "VISTA-55"
        complete_research(research, candidates)
        store.create(research)
        store.close()

        # Reproduce the v1 schema with the saved research snapshot and brief history.
        with connect(path, autocommit=False) as database:
            database.execute("DROP TABLE source_passage")
            database.execute("DROP TABLE source_document")
            database.execute("DROP TABLE research_evidence")
            database.execute("DROP TABLE research_candidate")
            database.execute("PRAGMA user_version = 1")
        database.close()
        store.start()
        candidate = candidates[0]
        old_offer = candidate.evidence[0]
        self.assertEqual(store.get_candidate(research.id, candidate.id), candidate)
        self.assertEqual(store.find_candidates_by_model(research.id, "VISTA-55"), [candidate])
        self.assertEqual(store.find_candidates_by_model(research.id, "VISTA-55B"), [])
        self.assertEqual(store.get_evidence(research.id, old_offer.id), old_offer)
        self.assertEqual(store.list_brief_revisions(research.id), [research.history[0]])

        refreshed = Evidence(
            id="new-offer", field="price_try", value=31_000, verification="verified",
            source_label="Sample seller", source_url="https://example.com/offer",
            source_id="seller-offer", source_passage="31,000 TL", checked_at=now(), mode="fixture",
        )
        candidate.evidence[0] = refreshed
        self.assertTrue(store.save(research, 1))
        store.close()
        store.start()
        self.assertEqual(store.get_candidate(research.id, candidate.id), candidate)
        self.assertEqual(store.get_evidence(research.id, old_offer.id), old_offer)
        self.assertEqual(store.get_evidence(research.id, refreshed.id), refreshed)
        self.assertIsNone(store.get_evidence("another-research", old_offer.id))

        candidate.evidence[0] = refreshed.model_copy(update={"id": old_offer.id})
        with self.assertRaisesRegex(ValueError, "already identifies a different observation"):
            store.save(research, 2)
        self.assertEqual(store.get(research.id)[1], 2)
        self.assertEqual(store.get_candidate(research.id, candidate.id).evidence[0], refreshed)
