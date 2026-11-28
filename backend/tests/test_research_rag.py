from __future__ import annotations

import asyncio
import hashlib
import json
import re

from fastapi.testclient import TestClient

from decimate_api.config import EMBEDDING_DIM, EMBEDDING_MODEL, Settings
from decimate_api.db.models import make_engine, make_session_factory
from decimate_api.domain.identity import same_product
from decimate_api.llm.sessions import SessionStore
from decimate_api.main import create_app
from decimate_api.rag import QdrantStore, RagService
from decimate_api.research.extract import deterministic_extract, extract_page
from decimate_api.research.types import FetchedPage, SearchResult
from decimate_api.services.runs import AppServices
from tests.conftest import Clock


class DeterministicTestEmbedder:
    """Offline 1024-d embedder matching Qwen3-Embedding-0.6B's vector dimension for RAG integration tests."""

    dim = EMBEDDING_DIM

    def _vec(self, text: str) -> list[float]:
        v = [0.0] * self.dim
        for tok in re.findall(r"[a-z0-9]+", text.lower()):
            h = int.from_bytes(hashlib.sha256(tok.encode()).digest()[:4], "little") % self.dim
            v[h] += 1.0
        norm = sum(x * x for x in v) ** 0.5 or 1.0
        return [x / norm for x in v]

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    async def embed_query(self, text: str) -> list[float]:
        return self._vec(text)


class FakeSearch:
    name = "fake_search"

    def __init__(self, results_by_query: dict[str, list[SearchResult]], default: list[SearchResult]) -> None:
        self.results_by_query = results_by_query
        self.default = default
        self.queries: list[str] = []

    async def search(self, query: str, max_results: int = 8) -> list[SearchResult]:
        self.queries.append(query)
        for k, v in self.results_by_query.items():
            if k in query.lower():
                return v[:max_results]
        return self.default[:max_results]


class FakeFetcher:
    name = "fake_fetcher"

    def __init__(self, pages: dict[str, FetchedPage]) -> None:
        self.pages = pages
        self.fetched: list[str] = []

    async def fetch(self, url: str) -> FetchedPage:
        self.fetched.append(url)
        return self.pages[url]

    async def close(self) -> None:
        return None


def _jsonld_html(name: str, model: str, price: float, size_in: int, hdmi21: bool) -> str:
    ld = {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": name,
        "brand": {"@type": "Brand", "name": name.split()[0]},
        "model": model,
        "offers": {"@type": "Offer", "price": price, "priceCurrency": "TRY", "availability": "https://schema.org/InStock", "seller": {"@type": "Organization", "name": "TestShop"}},
        "additionalProperty": [
            {"@type": "PropertyValue", "name": "Screen size", "value": f"{size_in}\""},
            {"@type": "PropertyValue", "name": "HDMI 2.1", "value": "Yes" if hdmi21 else "No"},
        ],
    }
    return f"<html><head><title>{name}</title><script type='application/ld+json'>{json.dumps(ld)}</script></head><body><h1>{name}</h1><p>Price: {price} TL</p></body></html>"


def test_deterministic_and_grounded_llm_extraction_and_variant_guard() -> None:
    clock = Clock()
    # Variant protection: 55" vs 65" of the same series must not merge
    assert not same_product("Samsung 55Q80C", "QE55Q80CATXTK", "Samsung 65Q80C", "QE65Q80CATXTK")
    assert same_product("Samsung 55Q80C 4K Smart TV", "QE55Q80CATXTK", "Samsung QE55Q80CATXTK TV", "QE55Q80CATXTK")

    page = FetchedPage(
        url="https://www.teknosa.com/tv-a",
        final_url="https://www.teknosa.com/tv-a",
        ok=True,
        retrieved_at=clock.now,
        title="Alpha 55Q10 TV",
        text="Alpha 55Q10 TV\nScreen size: 55\"\nHDMI 2.1: Yes\nPrice: 28.000 TL",
        html=_jsonld_html("Alpha 55Q10", "AQ5510", 28000, 55, True),
    )
    det = deterministic_extract(page)
    assert len(det.products) == 1
    assert det.products[0].offers[0].price == 28000

    class HallucinatingLLM:
        async def complete_text(self, system: str, user: str, temperature: float = 0.2) -> str:
            return ""

        async def complete_json(self, system: str, user: str, schema, temperature: float = 0.0):  # noqa: ANN001, ANN201
            return schema.model_validate(
                {
                    "page_type": "product",
                    "products": [
                        {
                            "name": "Alpha 55Q10",
                            "model": "AQ5510",
                            "specs": [
                                {"label": "Panel type", "value": "OLED", "passage": "Made-up passage not on the page"},
                                {"label": "Screen size", "value": "55\"", "passage": "Screen size: 55\""},
                            ],
                            "offers": [
                                {"price": 19999, "currency": "TRY", "passage": "Price: 28.000 TL"},  # price mismatch!
                            ],
                        }
                    ],
                }
            )

    res = asyncio.run(extract_page(page, HallucinatingLLM(), "tv"))
    assert res.rejected == 2  # hallucinated OLED spec + mismatched price rejected
    assert not any(s.label == "Panel type" for s in res.products[0].specs)


def test_langgraph_pipeline_sse_and_qdrant_rag(tmp_path) -> None:  # noqa: ANN001
    clock = Clock()
    pages = {
        "https://www.teknosa.com/alpha-55": FetchedPage(
            url="https://www.teknosa.com/alpha-55",
            final_url="https://www.teknosa.com/alpha-55",
            ok=True,
            retrieved_at=clock.now,
            title="Alpha 55Q10",
            text="Alpha 55Q10\nScreen size: 55\"\nHDMI 2.1: Yes\nPrice: 27.500 TL",
            html=_jsonld_html("Alpha 55Q10", "AQ5510", 27500, 55, True),
            fetcher="fake",
        ),
        "https://www.vatanbilgisayar.com/beta-55": FetchedPage(
            url="https://www.vatanbilgisayar.com/beta-55",
            final_url="https://www.vatanbilgisayar.com/beta-55",
            ok=True,
            retrieved_at=clock.now,
            title="Beta 55U70",
            text="Beta 55U70\nScreen size: 55\"\nHDMI 2.1: No\nPrice: 24.000 TL",
            html=_jsonld_html("Beta 55U70", "BU5570", 24000, 55, False),
            fetcher="fake",
        ),
        "https://www.hepsiburada.com/gamma-50": FetchedPage(
            url="https://www.hepsiburada.com/gamma-50",
            final_url="https://www.hepsiburada.com/gamma-50",
            ok=True,
            retrieved_at=clock.now,
            title="Gamma 50X10",
            text="Gamma 50X10\nScreen size: 50\"\nHDMI 2.1: Yes\nPrice: 19.000 TL",
            html=_jsonld_html("Gamma 50X10", "GX5010", 19000, 50, True),
            fetcher="fake",
        ),
    }
    search = FakeSearch(
        {},
        [
            SearchResult("https://www.teknosa.com/alpha-55", "Alpha 55Q10"),
            SearchResult("https://www.vatanbilgisayar.com/beta-55", "Beta 55U70"),
            SearchResult("https://www.hepsiburada.com/gamma-50", "Gamma 50X10"),
        ],
    )
    fetcher = FakeFetcher(pages)

    cfg = Settings(
        database_url=f"sqlite:///{tmp_path / 'pipe.db'}",
        qdrant_url=None,
        qdrant_path=None,  # :memory:
        rag_enabled=True,
        target_candidates_min=3,
        max_search_queries=2,
        _env_file=None,
    )
    assert EMBEDDING_MODEL == "Qwen/Qwen3-Embedding-0.6B"
    assert EMBEDDING_DIM == 1024

    rag = RagService(DeterministicTestEmbedder(), QdrantStore(cfg))
    engine = make_engine(cfg.database_url)
    svc = AppServices(
        cfg,
        make_session_factory(engine),
        SessionStore(cfg.session_ttl_minutes * 60),
        clock=clock,
        fetcher_factory=lambda: fetcher,
        search_provider=search,
        rag=rag,
    )
    app = create_app(cfg, svc)

    with TestClient(app) as client:
        sid = client.post("/api/v1/sessions", json={"title": "TV Pipeline"}).json()["id"]
        client.post(f"/api/v1/sessions/{sid}/messages", json={"content": "I need a TV for PS5, at least 55 inch, max 30,000 TL"})
        assert client.post(f"/api/v1/sessions/{sid}/brief/confirm").status_code == 200

        run_res = client.post(f"/api/v1/sessions/{sid}/research", json={"task": "initial_research"})
        assert run_res.status_code == 202
        run_id = run_res.json()["id"]

        # Stream SSE until terminal event
        sse_lines: list[str] = []
        with client.stream("GET", f"/api/v1/sessions/{sid}/research/stream", params={"run_id": run_id}) as resp:
            assert resp.status_code == 200
            for line in resp.iter_lines():
                if line:
                    sse_lines.append(line)
        sse_text = "\n".join(sse_lines)
        assert "event: run_started" in sse_text
        assert "event: run_finished" in sse_text

        run_detail = client.get(f"/api/v1/sessions/{sid}/research/{run_id}").json()
        assert run_detail["status"] == "completed"

        cands = {c["name"]: c for c in client.get(f"/api/v1/sessions/{sid}/candidates").json()}
        assert cands["Alpha 55Q10"]["state"] == "active"
        assert cands["Beta 55U70"]["state"] == "active"  # preference miss (no HDMI 2.1) never auto-eliminates
        assert cands["Gamma 50X10"]["state"] == "eliminated"  # hard violation (50" < 55")

        # Decision support created a preference suggestion for Beta 55U70
        suggs = client.get(f"/api/v1/sessions/{sid}/suggestions").json()
        assert len(suggs) == 1 and suggs[0]["candidate_id"] == cands["Beta 55U70"]["id"]

        # RAG search retrieves indexed evidence with source metadata
        rag_res = client.get(f"/api/v1/sessions/{sid}/evidence/search", params={"q": "Alpha 55Q10 HDMI 2.1"})
        assert rag_res.status_code == 200
        hits = rag_res.json()["hits"]
        assert hits
        assert any(h["metadata"].get("source_url") == "https://www.teknosa.com/alpha-55" for h in hits)

        # Re-running explain/research does not refetch recent URLs unnecessarily
        fetched_before = len(fetcher.fetched)
        run2 = client.post(f"/api/v1/sessions/{sid}/research", json={"task": "initial_research"}).json()
        with client.stream("GET", f"/api/v1/sessions/{sid}/research/stream", params={"run_id": run2["id"]}) as resp:
            for _ in resp.iter_lines():
                pass
        assert len(fetcher.fetched) == fetched_before  # skipped because candidates & evidence are already satisfied
