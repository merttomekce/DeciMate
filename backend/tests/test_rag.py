from os import environ
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from fastapi.testclient import TestClient
from sqlalchemy import text

from decimate_api.main import create_app
from decimate_api.research_models import Brief, Candidate, Evidence, Research, SourceDocument, now
from decimate_api.research_store import ResearchStore


class RetrievalTest(TestCase):
    def test_quoted_evidence_backfill_review_handoff_and_owner_scoping(self):
        path = Path(self.enterContext(TemporaryDirectory())) / "test.db"
        store = ResearchStore(path)
        self.addCleanup(store.close)
        store.start()
        quote = Evidence(id="quote", field="price_try", value=20000, verification="verified",
                         source_label="seller", source_url="https://example.com/item",
                         checked_at=now(), mode="manual", quote="Bugünkü fiyat 20000 TL.")
        candidate = Candidate(id="tv", name="Vista", model_code="VISTA-55", note="", evidence=[quote])
        state = Research(brief=Brief(category="television"), request="TV", confirmed=True, candidates=[candidate])
        store.create(state)
        with store.engine.begin() as db:
            db.execute(text("DROP TABLE rag_passage"))
            db.execute(text("DROP TABLE rag_document"))
        store.start()
        self.assertEqual(store.list_passages(state.id, "", "VISTA-55")[0].text, quote.quote)
        self.assertIsNone(store.list_passages(state.id, "different-owner", "VISTA-55"))
        review = SourceDocument(source_url="https://example.com/item#r1", model_code="VISTA-55",
                                kind="review", mode="fixture", checked_at=now(), text="Kurulumu kolaydı.")
        self.assertTrue(store.save(state, 1, sources=[(candidate.id, review)]))
        with self.assertRaises(ValueError):
            store.save(state, 2, sources=[(candidate.id, review.model_copy(update={"model_code": "other"}))])
        self.assertEqual(store.get(state.id)[1], 2)
        store.create(state.model_copy(update={"id": "private"}), owner="alice")
        url = f"/api/research/{state.id}/passages/search"
        params = {"model_code": "VISTA-55", "q": "Kurulumu", "kind": "review", "limit": 1}
        # Simulate the passage table names from the earlier shared database branch.
        original = store.list_passages(state.id, "", "VISTA-55")
        with store.engine.begin() as db:
            db.execute(text("CREATE TABLE source_document AS SELECT * FROM rag_document"))
            db.execute(text("CREATE TABLE source_passage AS SELECT * FROM rag_passage"))
            db.execute(text("DROP TABLE rag_passage"))
            db.execute(text("DROP TABLE rag_document"))
        store.start()
        self.assertEqual(store.list_passages(state.id, "", "VISTA-55"), original)
        with TestClient(create_app(path)) as api:
            result = api.get(url, params=params)
            self.assertEqual(result.status_code, 200)
            hit, = result.json()
            self.assertEqual(hit["source_url"], str(review.source_url))
            self.assertEqual(hit["text"], review.text)
            self.assertEqual(api.get(url, params=params | {"model_code": "VISTA-50"}).json(), [])
            self.assertEqual(api.get("/api/research/private/passages/search", params=params).status_code, 404)
            if environ.get("DECIMATE_EMBEDDING_DIR"):
                semantic = api.get(url, params=params | {"method": "semantic", "q": review.text})
                self.assertEqual(semantic.json(), [hit])
