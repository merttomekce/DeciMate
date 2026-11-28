"""RAG over previously collected evidence: fixed Qwen3-Embedding-0.6B (1024-d) + Qdrant.

Qdrant is a retrieval index only. Exact application state lives in SQLite; every point
carries ids (evidence_id, candidate_id, research_id) so a re-index never touches decisions.
"""

from __future__ import annotations

import asyncio
import re
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

from .config import EMBEDDING_DIM, EMBEDDING_MODEL, Settings
from .db.models import Evidence

NS = uuid.UUID("6f1f6f54-2d77-4b7e-9d0a-5a1a5a5e7c11")


class RagUnavailable(Exception):
    pass


class Embedder(Protocol):
    dim: int

    async def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    async def embed_query(self, text: str) -> list[float]: ...


class SentenceTransformerEmbedder:
    """The embedding model is a product constant. It is never derived from the chat model."""

    dim = EMBEDDING_DIM

    def __init__(self, model_name: str = EMBEDDING_MODEL) -> None:
        self.model_name = model_name
        self._model = None
        self._lock = asyncio.Lock()

    def _load(self):  # noqa: ANN202
        if self._model is None:
            try:
                from sentence_transformers import SentenceTransformer
            except ImportError as exc:
                raise RagUnavailable("sentence-transformers is not installed (pip install 'decimate-api[embeddings]').") from exc
            try:
                self._model = SentenceTransformer(self.model_name)
            except Exception as exc:  # noqa: BLE001 - download/offline problems
                raise RagUnavailable(f"Could not load {self.model_name}: {exc}") from exc
            got = self._model.get_sentence_embedding_dimension()
            if got != EMBEDDING_DIM:
                raise RagUnavailable(f"{self.model_name} produced {got}-d vectors; expected {EMBEDDING_DIM}.")
        return self._model

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        def run() -> list[list[float]]:
            return self._load().encode(texts, normalize_embeddings=True, batch_size=16).tolist()

        async with self._lock:
            return await asyncio.to_thread(run)

    async def embed_query(self, text: str) -> list[float]:
        def run() -> list[float]:
            m = self._load()
            return m.encode([text], prompt_name="query", normalize_embeddings=True)[0].tolist()

        async with self._lock:
            return await asyncio.to_thread(run)


@dataclass
class Passage:
    id: str
    text: str
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass
class Hit:
    score: float
    text: str
    payload: dict[str, Any]


class QdrantStore:
    def __init__(self, settings: Settings) -> None:
        self._s = settings
        self._client = None
        self._ready = False
        self._lock = threading.Lock()

    def _c(self):  # noqa: ANN202
        if self._client is None:
            from qdrant_client import QdrantClient

            if self._s.qdrant_url:
                self._client = QdrantClient(url=self._s.qdrant_url, timeout=30)
            elif self._s.qdrant_path:
                self._client = QdrantClient(path=self._s.qdrant_path)
            else:
                self._client = QdrantClient(":memory:")
        return self._client

    def _ensure_locked(self) -> None:
        if self._ready:
            return
        from qdrant_client import models as qm

        c = self._c()
        name = self._s.qdrant_collection
        try:
            exists = c.collection_exists(name)
            if not exists:
                c.create_collection(name, vectors_config=qm.VectorParams(size=EMBEDDING_DIM, distance=qm.Distance.COSINE))
                if self._s.qdrant_url:
                    for f in ("research_id", "candidate_id", "evidence_id"):
                        try:
                            c.create_payload_index(name, f, qm.PayloadSchemaType.KEYWORD)
                        except Exception:  # noqa: BLE001
                            pass
            else:
                size = c.get_collection(name).config.params.vectors.size
                if size != EMBEDDING_DIM:
                    raise RagUnavailable(f"Qdrant collection '{name}' has {size}-d vectors; expected {EMBEDDING_DIM}.")
        except RagUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001
            raise RagUnavailable(f"Qdrant is not reachable: {exc}") from exc
        self._ready = True

    def ensure(self) -> None:
        with self._lock:
            self._ensure_locked()

    def upsert(self, passages: list[Passage], vectors: list[list[float]]) -> None:
        from qdrant_client import models as qm

        with self._lock:
            self._ensure_locked()
            self._c().upsert(
                self._s.qdrant_collection,
                points=[qm.PointStruct(id=p.id, vector=v, payload={**p.payload, "text": p.text}) for p, v in zip(passages, vectors, strict=True)],
            )

    def search(self, vector: list[float], research_id: str, candidate_id: str | None, limit: int) -> list[Hit]:
        from qdrant_client import models as qm

        with self._lock:
            self._ensure_locked()
            must = [qm.FieldCondition(key="research_id", match=qm.MatchValue(value=research_id))]
            if candidate_id:
                must.append(qm.FieldCondition(key="candidate_id", match=qm.MatchValue(value=candidate_id)))
            res = self._c().query_points(self._s.qdrant_collection, query=vector, query_filter=qm.Filter(must=must), limit=limit, with_payload=True).points
        return [Hit(score=float(r.score), text=(r.payload or {}).get("text", ""), payload={k: v for k, v in (r.payload or {}).items() if k != "text"}) for r in res]


def chunk_text(text: str, size: int = 900, overlap: int = 120, max_chunks: int = 12) -> list[str]:
    text = re.sub(r"\n{3,}", "\n\n", text or "").strip()
    out, i = [], 0
    while i < len(text) and len(out) < max_chunks:
        out.append(text[i : i + size])
        i += size - overlap
    return out


class RagService:
    def __init__(self, embedder: Embedder, store: QdrantStore) -> None:
        self.embedder, self.store = embedder, store

    async def _upsert(self, passages: list[Passage]) -> None:
        if not passages:
            return
        vectors = await self.embedder.embed_documents([p.text for p in passages])
        await asyncio.to_thread(self.store.upsert, passages, vectors)

    async def index_evidence(self, rows: list[Evidence], product_names: dict[str, str]) -> list[str]:
        passages = [
            Passage(
                id=str(uuid.uuid5(NS, f"evidence:{e.id}")),
                text=f"{product_names.get(e.candidate_id, '')} | {e.key}: {e.value}" + (f" | {e.passage}" if e.passage else ""),
                payload={
                    "research_id": e.research_id, "candidate_id": e.candidate_id, "evidence_id": e.id, "product": product_names.get(e.candidate_id, ""), "source_url": e.source_url,
                    "source_type": e.source_type, "retrieved_at": e.retrieved_at.isoformat(), "claim_key": e.key, "claim_value": e.value, "kind": e.kind, "passage": e.passage,
                },
            )
            for e in rows
        ]
        await self._upsert(passages)
        return [e.id for e in rows]

    async def index_page(self, research_id: str, candidate_id: str | None, product: str | None, url: str, source_type: str, retrieved_at: datetime, text: str) -> int:
        passages = [
            Passage(
                id=str(uuid.uuid5(NS, f"page:{research_id}:{url}:{i}")), text=chunk,
                payload={"research_id": research_id, "candidate_id": candidate_id, "product": product, "source_url": url, "source_type": source_type, "retrieved_at": retrieved_at.isoformat(), "kind": "page_passage", "chunk": i},
            )
            for i, chunk in enumerate(chunk_text(text))
        ]
        await self._upsert(passages)
        return len(passages)

    async def search(self, research_id: str, query: str, candidate_id: str | None = None, limit: int = 6) -> list[Hit]:
        vec = await self.embedder.embed_query(query)
        return await asyncio.to_thread(self.store.search, vec, research_id, candidate_id, limit)


def build_rag(settings: Settings) -> RagService | None:
    if not settings.rag_enabled:
        return None
    return RagService(SentenceTransformerEmbedder(), QdrantStore(settings))
