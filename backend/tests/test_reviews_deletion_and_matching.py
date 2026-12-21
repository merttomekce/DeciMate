"""Tests for review extraction/analysis, conversation history deletion, and semantic/LLM product matching."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from fastapi.testclient import TestClient

from decimate_api.main import create_app
from decimate_api.model_connection.config import CloudConnection
from decimate_api.research_models import (
    AttributeEvidence,
    Brief,
    Candidate,
    Evidence,
    Requirement,
    Research,
)
from decimate_api.scraping.adapters.amazon_tr import _enrich_amazon_detail
from decimate_api.scraping.adapters.base import SourceConfigRecord, listing_from_product_dict
from decimate_api.scraping.comparison import build_comparison
from decimate_api.scraping.feature_evaluator import (
    evaluate_candidates_with_llm,
    evaluate_product_semantics,
)
from decimate_api.scraping.matching import merge_normalized_candidates
from decimate_api.scraping.models import RawProductListing, RawReview
from decimate_api.scraping.normalize import normalize_listing
from decimate_api.scraping.registry import ScrapingStore
from decimate_api.scraping.review_analyzer import analyze_candidate_reviews


class _FakeGateway:
    def __init__(self, responses: list[str] | Exception):
        self._responses = responses
        self.calls = 0

    async def complete(self, connection, system: str, prompt: str, *, max_tokens: int, photo=None) -> str:
        self.calls += 1
        if isinstance(self._responses, Exception):
            raise self._responses
        return self._responses[min(self.calls - 1, len(self._responses) - 1)]


def _dummy_conn() -> CloudConnection:
    return CloudConnection(mode="cloud", provider="openai", model="gpt-4o-mini", api_key="sk-test-only-123456")


def _live_candidate(
    cid: str,
    name: str,
    *,
    brand: str | None = None,
    note: str = "",
    attrs: list[tuple[str, str, str]] | None = None,
    variants: list[str] | None = None,
    price: float | None = 2500.0,
) -> Candidate:
    ts = datetime.now(UTC)
    ev = []
    if price is not None:
        ev.append(
            Evidence(
                id=f"{cid}-price",
                field="price_try",
                value=price,
                verification="verified",
                source_label="Store",
                source_url=f"https://store.example/{cid}",
                checked_at=ts,
                mode="live",
            )
        )
    attributes = [
        AttributeEvidence(
            id=f"{cid}-a{i}",
            name=n,
            value=v,
            verification=ver,  # type: ignore[arg-type]
            source_label="Store",
            source_url=f"https://store.example/{cid}",
            checked_at=ts,
        )
        for i, (n, v, ver) in enumerate(attrs or [])
    ]
    return Candidate(
        id=cid,
        name=name,
        brand=brand,
        note=note,
        variants=variants or [],
        product_url=f"https://store.example/{cid}",
        evidence=ev,
        attributes=attributes,
    )


class ReviewExtractionAndAnalysisTests(TestCase):
    def test_jsonld_reviews_dedupe_and_variant_guard(self) -> None:
        ts = datetime.now(UTC)
        obj = {
            "@type": "Product",
            "@id": "https://shop.example/p/phone-256gb",
            "name": "Example Phone 256GB Black",
            "model": "EP-256",
            "aggregateRating": {"@type": "AggregateRating", "ratingValue": "8.4", "bestRating": "10", "reviewCount": "42"},
            "review": [
                {
                    "@type": "Review",
                    "reviewBody": "Great battery life and smooth screen.",
                    "reviewRating": {"@type": "Rating", "ratingValue": 5, "bestRating": 5},
                    "author": {"@type": "Person", "name": "Alice"},
                    "datePublished": "2026-12-01",
                    "itemReviewed": {"@type": "Product", "model": "EP-256", "name": "Example Phone 256GB Black"},
                },
                {
                    "@type": "Review",
                    "reviewBody": "great  battery life and smooth screen.",
                    "reviewRating": {"@type": "Rating", "ratingValue": 5, "bestRating": 5},
                },
                {
                    "@type": "Review",
                    "reviewBody": "Wrong model review must be rejected.",
                    "itemReviewed": {"@type": "Product", "model": "OTHER-128", "name": "Example Phone 128GB White"},
                },
                {
                    "@type": "Review",
                    "reviewBody": "Conflicting storage variant must be rejected.",
                    "itemReviewed": {"@type": "Product", "model": "EP-256", "name": "Example Phone 128GB Black"},
                },
            ],
        }
        listing = listing_from_product_dict(
            obj,
            source_key="generic",
            source_name="Shop",
            page_url="https://shop.example/p/phone-256gb",
            retrieved_at=ts,
            detail_level="detail",
        )
        self.assertIsNotNone(listing)
        assert listing is not None
        self.assertAlmostEqual(listing.average_rating or 0, 4.2, places=2)
        self.assertEqual(listing.review_count, 42)
        self.assertEqual(len(listing.reviews), 1)
        self.assertEqual(listing.reviews[0].author, "Alice")

    def test_amazon_review_extraction_and_variant_guard(self) -> None:
        ts = datetime.now(UTC)
        html = """
        <span id="acrPopover" title="5 yıldız üzerinden 4,6"></span>
        <span id="acrCustomerReviewText">(1.250)</span>
        <div id="variation_color_name"><span class="selection">Siyah</span></div>
        <div data-hook="review">
          <i data-hook="review-star-rating"><span>5,0</span></i>
          <a data-hook="review-title">Harika ses</a>
          <span data-hook="review-date">12 Aralık 2026</span>
          <a data-hook="format-strip">Renk: Siyah</a>
          <span data-hook="avp-badge">Verified</span>
          <div data-hook="review-body">Ses kalitesi çok iyi ve oldukça rahat.</div>
        </div>
        <div data-hook="review">
          <i data-hook="review-star-rating"><span>2,0</span></i>
          <a data-hook="format-strip">Renk: Beyaz</a>
          <div data-hook="review-body">Beyaz rengi hemen kirlendi.</div>
        </div>
        <div id="reviews-medley-footer"></div>
        """
        base = RawProductListing(
            source_key="amazon_tr",
            source_name="Amazon Türkiye",
            name="Test Headphones",
            url="https://www.amazon.com.tr/dp/B000000001",
            page_url="https://www.amazon.com.tr/dp/B000000001",
            model_code="B000000001",
            retrieved_at=ts,
        )
        enriched = _enrich_amazon_detail(base, html, base.url, ts)
        self.assertEqual(enriched.average_rating, 4.6)
        self.assertEqual(enriched.review_count, 1250)
        self.assertEqual(len(enriched.reviews), 1)
        self.assertIn("Ses kalitesi", enriched.reviews[0].text)
        self.assertTrue(enriched.reviews[0].verified_purchase)

    def test_amazon_structured_reviews_match_the_product(self) -> None:
        ts = datetime.now(UTC)
        url = "https://www.amazon.com.tr/dp/B000000001"
        item = RawProductListing(source_key="amazon_tr", source_name="Amazon Türkiye",
                                 name="TV", url=url, page_url=url, model_code="B000000001", retrieved_at=ts)
        html = """<script type="application/ld+json">[
            {"@type":"Product","sku":"B000000002","review":{"reviewBody":"Other model"}},
            {"@type":"Product","sku":"B000000001","review":{"reviewBody":"Ses çok güzel."}}
        ]</script>"""
        self.assertEqual([r.text for r in _enrich_amazon_detail(item, html, url, ts).reviews], ["Ses çok güzel."])

    def test_review_analyzer_many_few_zero_duplicate_and_malformed_llm(self) -> None:
        ts = datetime.now(UTC)
        # 1. Many positive & negative reviews (deduped across merge)
        raw_many = RawProductListing(
            source_key="akakce",
            source_name="Akakçe",
            name="SoundPro X1 Headphones",
            url="https://www.akakce.com/x1.html",
            page_url="https://www.akakce.com/x1.html",
            retrieved_at=ts,
            average_rating=3.6,
            review_count=5,
            reviews=[
                RawReview(url="https://www.akakce.com/x1.html#1", model_code="X1", text="Great sound quality and very comfortable fit.", rating=5),
                RawReview(url="https://www.akakce.com/x1.html#2", model_code="X1", text="Ses kalitesi harika, kulakta çok rahat.", rating=5),
                RawReview(url="https://www.akakce.com/x1.html#3", model_code="X1", text="Ses kalitesi harika, kulakta çok rahat.", rating=5),  # dup
                RawReview(url="https://www.akakce.com/x1.html#4", model_code="X1", text="Cable durability issue, broke after a month.", rating=2),
                RawReview(url="https://www.akakce.com/x1.html#5", model_code="X1", text="Build quality and cable broke quickly.", rating=1),
                RawReview(url="https://www.akakce.com/x1.html#6", model_code="X1", text="Good sound and comfortable for calls.", rating=4),
            ],
        )
        # 2. Only 1 review -> limited sample & low confidence cap
        raw_few = RawProductListing(
            source_key="gratis",
            source_name="Gratis",
            name="Glow Mascara",
            url="https://www.gratis.com/glow-p-1",
            page_url="https://www.gratis.com/glow-p-1",
            retrieved_at=ts,
            reviews=[
                RawReview(url="https://www.gratis.com/glow-p-1#1", model_code="1", text="Tek kelime mükemmel.", rating=5),
            ],
        )
        # 3. No reviews -> never generates summary, never calls LLM
        raw_zero = RawProductListing(
            source_key="fiyatgetir",
            source_name="Fiyatgetir",
            name="Silent Mouse",
            url="https://fiyatgetir.com/p/mouse",
            page_url="https://fiyatgetir.com/p/mouse",
            retrieved_at=ts,
        )
        norms, _, _ = merge_normalized_candidates([
            normalize_listing(raw_many, "s1"),
            normalize_listing(raw_few, "s2"),
            normalize_listing(raw_zero, "s3"),
        ])
        self.assertEqual(len(norms[0].collected_reviews), 5)  # duplicate removed

        # Deterministic mode (no LLM): 3 positive vs 2 negative reviews -> mixed sentiment
        meta = asyncio.run(analyze_candidate_reviews(None, None, "headphones", norms))
        self.assertEqual(meta["mode"], "deterministic_fallback")
        self.assertIsNotNone(norms[0].review_summary)
        self.assertEqual(norms[0].overall_review_sentiment, "mixed")
        self.assertIn("Sound quality", norms[0].positive_aspects)
        self.assertIn("Build quality and durability", norms[0].negative_aspects)
        self.assertLessEqual(norms[1].review_analysis_confidence or 1.0, 0.35)
        self.assertIn("limited sample", (norms[1].review_summary or "").casefold())
        self.assertIsNone(norms[2].review_summary)
        self.assertIsNone(norms[2].overall_review_sentiment)

        # Zero-review list does not call LLM at all
        fg_zero = _FakeGateway(["should not be called"])
        asyncio.run(analyze_candidate_reviews(fg_zero, _dummy_conn(), "mouse", [norms[2]]))
        self.assertEqual(fg_zero.calls, 0)

        # Malformed LLM response falls back safely without crashing
        fg_bad = _FakeGateway(["{not valid json"])
        bad_meta = asyncio.run(analyze_candidate_reviews(fg_bad, _dummy_conn(), "headphones", [norms[0]]))
        self.assertEqual(bad_meta["fallback_summarized"], 1)
        self.assertIsNotNone(norms[0].review_summary)

        # Valid LLM response applies summary and keeps confidence capped for small samples
        llm_payload = json.dumps({
            "products": [
                {
                    "index": 0,
                    "overall_review_sentiment": "positive",
                    "review_summary": "Very good mascara overall.",
                    "positive_aspects": ["Volume"],
                    "negative_aspects": [],
                    "common_complaints": [],
                    "confidence": 0.99,
                }
            ]
        })
        fg_ok = _FakeGateway([llm_payload])
        asyncio.run(analyze_candidate_reviews(fg_ok, _dummy_conn(), "mascara", [norms[1]]))
        self.assertLessEqual(norms[1].review_analysis_confidence or 1.0, 0.35)
        self.assertIn("limited sample", (norms[1].review_summary or "").casefold())


    def test_comparison_only_shows_rating_and_count(self) -> None:
        cand = _live_candidate("x1", "SoundPro X1 Headphones")
        cand.review_summary = "Good sound."
        cand.overall_review_sentiment = "positive"
        cand.average_review_rating = 3.6
        cand.review_count = 5
        research = Research(request="headphones", confirmed=True, brief=Brief(category="headphones"), candidates=[cand])
        comp = build_comparison(research)
        rows = {r["key"]: r for r in comp["rows"]}
        self.assertNotIn("customer_reviews", rows)
        self.assertEqual(rows["rating"]["label"], "Rating")
        self.assertEqual(rows["rating"]["cells"][cand.id]["display"], "3.6/5 (5 ratings)")
        research.candidates[0].average_review_rating = None
        self.assertNotIn("rating", [r["key"] for r in build_comparison(research)["rows"]])


class HistoryDeletionTests(TestCase):
    def test_delete_conversation_persists_and_isolates_other_sessions(self) -> None:
        with TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "decimate.db"
            app = create_app(db_path)
            with TestClient(app) as client:
                r1 = client.post("/api/research", json={"request": "TV under 30000 TL"})
                r2 = client.post("/api/research", json={"request": "Laptop under 40000 TL"})
                self.assertEqual(r1.status_code, 201)
                self.assertEqual(r2.status_code, 201)
                id1, id2 = r1.json()["id"], r2.json()["id"]

                # Confirm and populate synthetic data + a scraping job for id1
                client.put(f"/api/research/{id1}/brief", json=r1.json()["brief"])
                client.post(f"/api/research/{id1}/run")
                from sqlalchemy import create_engine, URL
                eng = create_engine(URL.create("sqlite", database=str(db_path)))
                ss = ScrapingStore(eng)
                ss.start()
                jid = ss.create_job(id1, "television")
                self.assertIsNotNone(ss.get_job(jid))

                # Delete id1
                del_resp = client.delete(f"/api/research/{id1}")
                self.assertEqual(del_resp.status_code, 204)
                self.assertEqual(client.get(f"/api/research/{id1}").status_code, 404)
                self.assertEqual(client.delete(f"/api/research/{id1}").status_code, 404)

                # Verify id1's scrape job was removed while id2 remains intact
                self.assertIsNone(ss.get_job(jid))
                eng.dispose()
                remaining = client.get("/api/research").json()
                self.assertEqual([s["id"] for s in remaining], [id2])
                self.assertEqual(client.get(f"/api/research/{id2}").status_code, 200)


class SemanticAndLLMProductMatchingTests(TestCase):
    def test_all_section6_semantic_cases(self) -> None:
        kb_brief = Brief(
            category="keyboard",
            requirements=[
                Requirement(name="Color", value="red", required=True),
                Requirement(name="Connectivity", value="Wireless", required=True),
            ],
        )
        # 1. All confirmed -> MATCH
        c_match = _live_candidate(
            "k1",
            "Keychron Red Wireless Mechanical Keyboard",
            attrs=[("Color", "Red", "verified"), ("Connectivity", "Wireless", "verified")],
        )
        res_match = evaluate_product_semantics(kb_brief, c_match)
        self.assertEqual(res_match.status, "MATCH")
        self.assertEqual(res_match.candidate_status, "active")

        # 2. Color confirmed, connection unknown -> PENDING
        c_pend = _live_candidate("k2", "Acme Red Keyboard", attrs=[("Color", "Red", "verified")])
        res_pend = evaluate_product_semantics(kb_brief, c_pend)
        self.assertEqual(res_pend.status, "PENDING")
        self.assertEqual(res_pend.candidate_status, "pending")

        # 3. Explicitly black (even with unknown connection) -> EXCLUDE > PENDING
        c_excl = _live_candidate("k3", "Acme Black Keyboard", attrs=[("Color", "Black", "verified")])
        res_excl = evaluate_product_semantics(kb_brief, c_excl)
        self.assertEqual(res_excl.status, "EXCLUDE")
        self.assertEqual(res_excl.candidate_status, "eliminated")

        # 4. Wireless headphones + Bluetooth 5.3 -> MATCH
        hp_brief = Brief(category="headphones", requirements=[Requirement(name="Connectivity", value="Wireless", required=True)])
        c_bt = _live_candidate("h1", "Sony Headphones", attrs=[("Connectivity", "Bluetooth 5.3", "verified")])
        self.assertEqual(evaluate_product_semantics(hp_brief, c_bt).status, "MATCH")

        # 5. USB-C connector + Lightning connector -> EXCLUDE
        usb_brief = Brief(category="headphones", requirements=[Requirement(name="Connector", value="USB-C", required=True)])
        c_light = _live_candidate("h2", "Apple EarPods", attrs=[("Connector", "Lightning", "verified")])
        self.assertEqual(evaluate_product_semantics(usb_brief, c_light).status, "EXCLUDE")

        # 6. Waterproof headphones + missing rating -> PENDING
        wp_brief = Brief(category="headphones", requirements=[Requirement(name="Water resistance", value="Waterproof", required=True)])
        c_nowp = _live_candidate("h3", "Studio Over-Ear Headphones")
        self.assertEqual(evaluate_product_semantics(wp_brief, c_nowp).status, "PENDING")

        # 7. False substring protection: Redmi and Red switch must NOT match Color: Red
        red_brief = Brief(category="product", requirements=[Requirement(name="Color", value="red", required=True)])
        c_redmi = _live_candidate("p1", "Xiaomi Redmi Note 14 256GB")
        self.assertEqual(evaluate_product_semantics(red_brief, c_redmi).status, "PENDING")
        c_switch = _live_candidate("p2", "Gaming Mechanical Keyboard Red Switch")
        self.assertEqual(evaluate_product_semantics(red_brief, c_switch).status, "PENDING")
        # Real standalone color word in title still matches
        c_marker = _live_candidate("p3", "Edding Red Permanent Marker")
        self.assertEqual(evaluate_product_semantics(red_brief, c_marker).status, "MATCH")

    def test_llm_false_substring_guard_and_incomplete_fallback(self) -> None:
        brief = Brief(
            category="smartphone",
            requirements=[
                Requirement(name="Color", value="red", required=True),
                Requirement(name="Water resistance", value="Waterproof", required=True),
            ],
        )
        c_redmi = _live_candidate("r1", "Xiaomi Redmi Note 14")
        # LLM erroneously claims Color=MATCH from "Redmi" and omits Water resistance!
        bad_llm = json.dumps({
            "candidates": [
                {
                    "index": 0,
                    "requirements": [
                        {
                            "feature": "Color",
                            "requested_value": "red",
                            "detected_value": "Red",
                            "result": "MATCH",
                            "evidence": "Name contains Red.",
                        }
                    ],
                }
            ]
        })
        fg = _FakeGateway([bad_llm])
        asyncio.run(evaluate_candidates_with_llm(fg, _dummy_conn(), brief, [c_redmi]))
        by_req = {e.requirement: e for e in c_redmi.evaluations}
        self.assertEqual(by_req["Color"].result, "UNKNOWN")
        self.assertEqual(by_req["Water resistance"].result, "UNKNOWN")
        self.assertEqual(c_redmi.status, "pending")
        self.assertEqual(c_redmi.evaluation_status, "PENDING")

    def test_incomplete_research_without_requirements_does_not_label_match(self) -> None:
        cand = _live_candidate("u1", "Some Product")
        self.assertIsNone(cand.evaluation_status)
