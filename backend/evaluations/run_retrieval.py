"""Run from backend with python -m evaluations.run_retrieval."""
import json
from collections import defaultdict
from pathlib import Path

from decimate_api.passage_search import search_passages
from decimate_api.research_models import SourcePassage


def main() -> None:
    suite = json.loads(Path(__file__).with_name("tv_reviews.json").read_text(encoding="utf-8"))
    corpus = defaultdict(list)
    for review in suite["reviews"]:
        for position, text in enumerate(review["passages"], 1):
            corpus[review["model"]].append(SourcePassage(
                id=f"{review['id']}.{position}", document_id=review["id"],
                candidate_id=review["model"], model_code=review["model"],
                source_url=f"https://example.invalid/reviews/{review['id']}",
                kind="review", mode="fixture", checked_at="2026-12-02T00:00:00Z",
                position=position, text=text,
            ))

    matches = 0
    for question in suite["questions"]:
        passages = corpus[question["model"]]
        expected = set(question["expected"])
        if not passages or not expected.issubset(p.id for p in passages):
            raise ValueError(f"Invalid model or citation in {question}")
        hits = search_passages(passages, question["query"], limit=3)
        actual = [p.id for p in hits]
        exact = set(actual) == expected
        matches += exact
        print(question["model"], question["query"], "expected", sorted(expected),
              "returned", actual, "PASS" if exact else "MISS", sep=" | ")
    print(f"Exact citation set at 3: {matches}/{len(suite['questions'])}")


if __name__ == "__main__":
    main()
