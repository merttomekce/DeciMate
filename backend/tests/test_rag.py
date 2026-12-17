from os import environ
import json
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from fastapi.testclient import TestClient
from sqlalchemy import text

from decimate_api.main import create_app
from decimate_api.evidence_retrieval import EvidenceRetriever
from decimate_api.listings import listing_passages
from decimate_api.model_connection.shopping_chat import shopping_context
from decimate_api.research_models import Brief, Candidate, Evidence, Research, SourceDocument, now
from decimate_api.research_store import ResearchStore
from decimate_api.structured_passages import passage_specialist


class RetrievalTest(TestCase):
    def test_secondhand_offer_without_model_code_is_retrievable_and_owner_scoped(self):
        path = Path(self.enterContext(TemporaryDirectory())) / "used.db"
        store = ResearchStore(path)
        self.addCleanup(store.close)
        store.start()
        candidate = Candidate(id="secondhand-abc", listing_id="abc", name="Used TV", note="Good condition",
                              model_code=None, evidence=[Evidence(id="asking", field="price_try", value=12500,
                              verification="verified", source_label="Seller", source_url="/secondhand?listing=abc",
                              checked_at=now(), mode="live")])
        state = Research(request="Used TV", confirmed=True, brief=Brief(category="television"), candidates=[candidate])
        store.create(state, owner="buyer")
        docs = listing_passages(state, "https://decimate.example")
        self.assertTrue(store.save(state, 1, owner="buyer", sources=docs))
        hits = EvidenceRetriever(store).search(state.id, "buyer", candidate.id, "12500 TL", candidate_id=candidate.id)
        self.assertEqual(len(hits), 1)
        self.assertEqual(str(hits[0].source_url), "https://decimate.example/secondhand?listing=abc")
        self.assertIsNone(EvidenceRetriever(store).search(state.id, "seller", candidate.id, "12500 TL"))

    def test_shared_retriever_scopes_kind_candidate_owner_and_latest_source(self):
        path = Path(self.enterContext(TemporaryDirectory())) / "retriever.db"
        store = ResearchStore(path)
        self.addCleanup(store.close)
        store.start()
        candidates = [Candidate(id=id_, name=id_, model_code="TV-55", note="", evidence=[])
                      for id_ in ("first", "second")]
        state = Research(brief=Brief(category="television"), request="TV", confirmed=True, candidates=candidates)
        store.create(state, owner="alice")
        older = now() - timedelta(days=1)
        docs = [
            ("first", SourceDocument(source_url="https://example.com/offer", model_code="TV-55",
                                     kind="offer", mode="live", checked_at=older, text="Fiyat 20 bin lira")),
            ("second", SourceDocument(source_url="https://example.com/review", model_code="TV-55",
                                      kind="review", mode="live", checked_at=older, text="Kurulum kolay")),
        ]
        self.assertTrue(store.save(state, 1, owner="alice", sources=docs))
        newer = docs[0][1].model_copy(update={"checked_at": now(), "text": "Fiyat 21 bin lira"})
        self.assertTrue(store.save(state, 2, owner="alice", sources=[("first", newer)]))
        retriever = EvidenceRetriever(store)
        self.assertIsNone(retriever.search(state.id, "bob", "TV-55", "Fiyat"))
        self.assertEqual(retriever.search(state.id, "alice", "OTHER", "Fiyat"), [])
        hits = retriever.search(state.id, "alice", "TV-55", "Fiyat", kinds={"offer"}, candidate_id="first")
        self.assertEqual(len(hits), 2)
        latest = retriever.search(state.id, "alice", "TV-55", "Fiyat", kinds={"offer"},
                                  candidate_id="first", latest=True)
        self.assertEqual([(p.candidate_id, p.kind, p.text) for p in latest],
                         [("first", "offer", "Fiyat 21 bin lira")])
        self.assertEqual(retriever.search(state.id, "alice", "TV-55", "Kurulum", kinds={"offer"}), [])
        context = json.loads(shopping_context(state, "Fiyat", None, retrieved=latest))
        self.assertEqual(context["retrieved_sources"][0]["passage_id"], latest[0].id)
        self.assertEqual(context["retrieved_sources"][0]["source_url"], str(latest[0].source_url))

    def test_price_and_screen_specialists_use_attributable_passages_without_verifying_claims(self):
        path = Path(self.enterContext(TemporaryDirectory())) / "specialists.db"
        store = ResearchStore(path)
        self.addCleanup(store.close)
        store.start()
        candidate = Candidate(id="tv", name="TV", model_code="TV-55", note="", evidence=[])
        state = Research(brief=Brief(category="television"), request="TV", confirmed=True, candidates=[candidate])
        store.create(state)
        docs = [
            ("tv", SourceDocument(source_url="https://example.com/price", model_code="TV-55",
                                  kind="offer", mode="live", checked_at=now(), text="Fiyat 25.000 TL")),
            ("tv", SourceDocument(source_url="https://example.com/spec", model_code="TV-55",
                                  kind="specification", mode="live", checked_at=now(), text="Ekran boyutu 55 inç")),
        ]
        self.assertTrue(store.save(state, 1, sources=docs))
        retriever = EvidenceRetriever(store)
        price, = passage_specialist(retriever, state.id, "", "price_try")(state.brief, (candidate,))["tv"]
        screen, = passage_specialist(retriever, state.id, "", "screen_inches")(state.brief, (candidate,))["tv"]
        self.assertEqual((price.value, screen.value), (25000, 55))
        self.assertEqual((price.verification, screen.verification), ("unverified", "unverified"))
        self.assertTrue(price.source_id and screen.source_id)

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
