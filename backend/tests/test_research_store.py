import json
from pathlib import Path
from sqlite3 import connect
from tempfile import TemporaryDirectory
from unittest import TestCase

from decimate_api.decisions import confirm_brief
from decimate_api.research_models import Brief, Research, now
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
