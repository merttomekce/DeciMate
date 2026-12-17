"""Run from backend with python -m evaluations.run_retrieval."""
import argparse
import json
from collections import defaultdict
from pathlib import Path

from decimate_api.passage_search import search_passages
from decimate_api.research_models import SourcePassage


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--semantic-model-dir", type=Path)
    parser.add_argument("--corpus", type=Path, default=Path(__file__).with_name("tv_reviews.json"))
    args = parser.parse_args()
    semantic = None
    if args.semantic_model_dir:
        from decimate_api.semantic_search import SemanticSearch
        semantic = SemanticSearch(args.semantic_model_dir)

    suite = json.loads(args.corpus.read_text(encoding="utf-8"))
    corpus = defaultdict(list)
    for review in suite.get("reviews", []) + suite.get("sources", []):
        for position, text in enumerate(review["passages"], 1):
            corpus[review["model"]].append(SourcePassage(
                id=f"{review['id']}.{position}", document_id=review["id"],
                candidate_id=review["model"], model_code=review["model"],
                source_url=f"https://example.invalid/reviews/{review['id']}",
                kind=review.get("kind", "review"), mode="fixture", checked_at="2026-12-02T00:00:00Z",
                position=position, text=text,
            ))

    matches = 0
    by_type = defaultdict(list)
    for question in suite["questions"]:
        passages = [p for p in corpus[question["model"]]
                    if question.get("kind") is None or p.kind == question["kind"]]
        expected = set(question["expected"])
        if not passages or not expected.issubset(p.id for p in passages):
            raise ValueError(f"Invalid model or citation in {question}")
        if semantic:
            hits = semantic.search("benchmark", question["model"], passages, question["query"], 3)
        else:
            hits = search_passages(passages, question["query"], limit=3)
        actual = [p.id for p in hits]
        exact = set(actual) == expected
        matches += exact
        by_type[question["type"]].append(exact)
        print(question["model"], question["query"], "expected", sorted(expected),
              "returned", actual, "PASS" if exact else "MISS", sep=" | ")
    for category, results in by_type.items():
        print(f"{category}: {sum(results)}/{len(results)}")
    print(f"Exact citation set at 3: {matches}/{len(suite['questions'])}")


if __name__ == "__main__":
    main()
