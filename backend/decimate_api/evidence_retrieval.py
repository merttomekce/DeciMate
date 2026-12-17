"""Owner-scoped passage retrieval shared by research and model consumers."""
from collections.abc import Callable
from typing import Literal

from .passage_search import search_passages
from .research_models import SourcePassage, now
from .research_store import ResearchStore

SemanticRetriever = Callable[[str, str, list[SourcePassage], str, int], list[SourcePassage]]
Kind = Literal["review", "offer", "specification"]


class EvidenceRetriever:
    def __init__(self, store: ResearchStore, semantic: SemanticRetriever | None = None):
        self.store = store
        self.semantic = semantic

    def search(self, research_id: str, owner: str, model_code: str, query: str, limit: int = 5,
               *, kinds: set[Kind] | None = None, candidate_id: str | None = None,
               method: Literal["bm25", "semantic"] = "bm25", latest: bool = False,
               include_fixtures: bool = True) -> list[SourcePassage] | None:
        records = self.store.list_passages(research_id, owner, model_code)
        if records is None:
            return None
        at = now()
        records = [p for p in records if (kinds is None or p.kind in kinds)
                   and (candidate_id is None or p.candidate_id == candidate_id)
                   and (include_fixtures or p.mode != "fixture") and p.checked_at <= at]
        if latest:
            newest = {}
            for p in records:
                key = (p.candidate_id, p.kind, str(p.source_url))
                newest[key] = max(newest.get(key, (p.checked_at, p.document_id)),
                                  (p.checked_at, p.document_id))
            records = [p for p in records if (p.checked_at, p.document_id) ==
                       newest[(p.candidate_id, p.kind, str(p.source_url))]]
        if method == "semantic":
            if self.semantic is None:
                raise ValueError("Semantic retrieval is not configured.")
            return self.semantic(research_id, model_code, records, query, limit)
        return search_passages(records, query, limit)
