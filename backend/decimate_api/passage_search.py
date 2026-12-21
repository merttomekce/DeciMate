"""Lexical retrieval baseline for the bounded, model-specific demo corpus."""
import math
import re
import unicodedata
from collections import Counter

from .research_models import SourcePassage


def _tokens(text: str) -> list[str]:
    normalized = unicodedata.normalize("NFC", text).translate(str.maketrans("Iİ", "ıi")).lower()
    return re.findall(r"[^\W_]+", normalized)


def search_passages(passages: list[SourcePassage], query: str, limit: int) -> list[SourcePassage]:
    """Rank matching passages with BM25 (k1=1.2, b=0.75)."""
    terms = set(_tokens(query))
    if any(term.startswith(("puan", "derecelendirme", "yıldız", "yildiz")) or term in ("ratings", "stars") for term in terms):
        terms.add("rating")
    documents = [Counter(_tokens(passage.text)) for passage in passages]
    total_length = sum(document.total() for document in documents)
    if not total_length or not terms:
        return []
    average_length = total_length / len(documents)
    frequency = Counter(term for document in documents for term in terms.intersection(document))
    weights = {
        term: math.log1p((len(documents) - count + 0.5) / (count + 0.5))
        for term, count in frequency.items()
    }
    hits = []
    for passage, document in zip(passages, documents):
        length_factor = 1.2 * (0.25 + 0.75 * document.total() / average_length)
        score = sum(
            weights[term] * document[term] * 2.2 / (document[term] + length_factor)
            for term in sorted(terms.intersection(document))
        )
        if score:
            hits.append((score, passage))
    hits.sort(key=lambda hit: (-hit[0], hit[1].id))
    return [passage for _, passage in hits[:limit]]
