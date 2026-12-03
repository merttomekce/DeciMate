from unittest import TestCase
from unittest.mock import patch

from decimate_api.hifiberry_reviews import SourceUnavailable, fetch_reviews


class HiFiBerryReviewTest(TestCase):
    product = {"id": 42, "sku": "DAC-A", "type": "simple", "variations": []}

    def test_variant_mismatch_stops_before_reading_reviews(self):
        for product in (self.product | {"sku": "DAC-B"}, self.product | {"type": "variable"},
                        self.product | {"variations": [123]}):
            with self.subTest(product=product), patch("decimate_api.hifiberry_reviews._read", return_value=product) as read:
                with self.assertRaises(ValueError):
                    fetch_reviews(42, "DAC-A")
                self.assertEqual(read.call_count, 1)

    def test_only_corroborated_individual_reviews_survive(self):
        entry = {"id": 1, "product_id": 42, "review": "<p>A &amp; B</p>"}
        citation = {"id": 1, "post": 42, "content": {"rendered": "A &amp; B"}}
        entries = [entry, entry, entry | {"product_id": 55}, entry | {"id": 2}, entry | {"id": 3}]
        sources = [self.product, entries, citation, citation | {"id": 2, "post": 55},
                   citation | {"id": 3, "content": {"rendered": "different"}}]
        with patch("decimate_api.hifiberry_reviews._read", side_effect=sources):
            doc, = fetch_reviews(42, "DAC-A")
        self.assertEqual(doc.text, "A & B")
        self.assertEqual(doc.mode, "live")
        self.assertEqual(str(doc.source_url), "https://www.hifiberry.com/wp-json/wp/v2/comments/1")

    def test_invalid_list_is_reported_as_source_failure(self):
        with patch("decimate_api.hifiberry_reviews._read", side_effect=[self.product, {}]):
            with self.assertRaises(SourceUnavailable):
                fetch_reviews(42, "DAC-A")
