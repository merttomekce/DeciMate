"""Local semantic retrieval over immutable SQLite passage IDs."""
from pathlib import Path
from threading import Lock
from uuid import NAMESPACE_URL, uuid5

import numpy as np
import onnxruntime as ort
from qdrant_client import QdrantClient, models
from tokenizers import Tokenizer

from .research_models import SourcePassage


class SemanticSearch:
    def __init__(self, model_dir: Path):
        self.tokenizer = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=2048)
        options = ort.SessionOptions()
        options.intra_op_num_threads = 4
        self.encoder = ort.InferenceSession(
            str(model_dir / "model_q4.onnx"), options, providers=["CPUExecutionProvider"]
        )
        self.empty_cache = {
            item.name: np.empty((1, item.shape[1], 0, item.shape[3]), dtype=np.float32)
            for item in self.encoder.get_inputs() if item.name.startswith("past_key_values.")
        }
        self.index = QdrantClient(":memory:")
        self.index.create_collection("passages", vectors_config=models.VectorParams(
            size=1024, distance=models.Distance.COSINE,
        ))
        self.lock = Lock()

    def embed(self, text: str) -> list[float]:
        ids = np.asarray([self.tokenizer.encode(text).ids], dtype=np.int64)
        inputs = {"input_ids": ids, "attention_mask": np.ones_like(ids)}
        inputs["position_ids"] = np.arange(ids.shape[1], dtype=np.int64)[None, :]
        inputs.update(self.empty_cache)
        hidden = self.encoder.run(["last_hidden_state"], inputs)[0]
        vector = hidden[0, -1]
        return (vector / np.linalg.norm(vector)).tolist()

    def search(self, research_id: str, model_code: str, passages: list[SourcePassage],
               query: str, limit: int) -> list[SourcePassage]:
        if not passages or not query.strip():
            return []
        records = {str(uuid5(NAMESPACE_URL, f"{research_id}/{p.id}")): p for p in passages}
        scope = models.Filter(must=[
            models.FieldCondition(key="research_id", match=models.MatchValue(value=research_id)),
            models.FieldCondition(key="model_code", match=models.MatchValue(value=model_code)),
            models.HasIdCondition(has_id=list(records)),
        ])
        with self.lock:
            indexed = {p.id for p in self.index.retrieve(
                "passages", list(records), with_payload=False, with_vectors=False,
            )}
            missing = [
                models.PointStruct(id=key, vector=self.embed(p.text),
                                   payload={"research_id": research_id, "model_code": model_code,
                                            "passage_id": p.id})
                for key, p in records.items() if key not in indexed
            ]
            if missing:
                self.index.upsert("passages", missing)
            vector = self.embed("Instruct: Retrieve product reviews that answer the user's question.\nQuery: " + query)
            results = self.index.query_points("passages", query=vector, query_filter=scope,
                                              score_threshold=0.55, limit=limit)
        return [records[hit.id] for hit in results.points]
