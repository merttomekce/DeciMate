import json
from datetime import timedelta
from io import BytesIO
from unittest import TestCase
from unittest.mock import patch

from decimate_api.research_models import SourcePassage
from decimate_api.review_agent import LocalReviewModel, ReviewAgentError, fixture_themes, summarize


def passage(id, review, text, **overrides):
    fields = dict(id=id, document_id=review, position=1, candidate_id="vista", model_code="VISTA-55",
                  source_url=f"https://example.invalid/{review}", mode="fixture", kind="review",
                  checked_at="2026-12-02T00:00:00Z", text=text)
    return SourcePassage(**(fields | overrides))


class ReviewAgentTest(TestCase):
    def test_review_counts_latest_sources_and_conflicting_experiences(self):
        first = passage("1", "a", "Kurulumu kolaydı.")
        second = passage("2", "a", "Ayakları kolayca taktım.", position=2)
        negative = passage("3", "b", "Ayakları takarken zorlandım, yardım gerekti.")
        stale = first.model_copy(update={"id": "4", "document_id": "old",
                                         "checked_at": first.checked_at - timedelta(days=1)})
        records = [first, second, negative, stale, passage("5", "c", first.text, kind="offer"),
                   passage("6", "d", first.text, model_code="VISTA-50")]
        result = summarize("VISTA-55", records, fixture_themes)
        self.assertEqual(result.review_count, 2)
        theme, = result.themes
        self.assertEqual((theme.sentiment, theme.review_count), ("mixed", 2))
        self.assertEqual(theme.positive.review_count, 1)
        self.assertEqual(theme.negative.review_count, 1)
        self.assertEqual(theme.positive.citations, [first, second])
        self.assertEqual(theme.negative.citations, [negative])

    def test_model_response_resolves_only_known_citations(self):
        records = [passage("p", "review", "Kurulumu kolaydı.")]
        model = LocalReviewModel("http://localhost:1234/v1", "test-model")
        for index in (1, 99):
            content = json.dumps({"themes": [{"label": "Montaj", "positive": [index], "negative": [],
                                              "positive_summary": "Kurulum kolay bulunmuş."}]})
            response = {"choices": [{"message": {"content": content}}]}
            with patch("decimate_api.review_agent.urlopen", return_value=BytesIO(json.dumps(response).encode())):
                if index == 1:
                    result = summarize("VISTA-55", records, model)
                    self.assertEqual(result.themes[0].positive.citations, records)
                else:
                    with self.assertRaises(ReviewAgentError):
                        summarize("VISTA-55", records, model)
