import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from decimate_api.model_connection.config import CloudConnection, LocalConnection
from decimate_api.model_connection.gateway import ModelUnavailable
from decimate_api.scraping.adapters import get_adapter
from decimate_api.scraping.adapters.base import SourceConfigRecord
from decimate_api.scraping.classifier import classify_unmapped_specs
from decimate_api.scraping.http import RequestBudget
from decimate_api.scraping.models import RawProductListing, RawSpec, SourcePlanStep
from decimate_api.scraping.normalize import normalize_listing
from decimate_api.scraping.registry import utcnow


class ExtraSpecsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.local = LocalConnection(mode="local", base_url="http://127.0.0.1:8001/v1")
        self.candidate = normalize_listing(RawProductListing(
            source_key="store", source_name="Store", url="https://shop.test/x1",
            page_url="https://shop.test/", name="ThinkPad X1", retrieved_at=utcnow(),
            specs=[RawSpec(label="Ekran Boyutu", value="14 inç"),
                   RawSpec(label="Tazeleme Oranı", value="120 Hz"),
                   RawSpec(label="XYZ", value="unknown")],
        ), "store")
        self.good = '{"mappings":{"Tazeleme Oranı":"refresh_rate"}}'

    async def classify(self, replies, connection=None):
        gateway = AsyncMock()
        gateway.complete.side_effect = replies
        used, meta = await classify_unmapped_specs(
            gateway, connection or self.local, "laptop", ["budget"], [self.candidate]
        )
        self.assertEqual(gateway.complete.await_count, meta["model_calls"])
        self.assertEqual(used, meta["status"] == "completed")
        return meta

    async def test_local_retries_truncated_output_once(self):
        meta = await self.classify(['{"mappings":{', '```json\n' + self.good + '\n```'])
        self.assertEqual(meta["model_calls"], 2)
        self.assertEqual(meta["mapped"], 1)
        spec = next(s for s in self.candidate.specs if s.key == "refresh_rate")
        self.assertEqual((spec.verification, spec.normalized_value), ("inferred", 120))
        self.assertEqual(spec.source_url, "https://shop.test/")

    async def test_keeps_valid_entries_only(self):
        meta = await self.classify([json.dumps({"mappings": {
            "Tazeleme Oranı": "refresh_rate", "XYZ": ["bad"], "Invented": "weight",
        }})])
        self.assertEqual(meta["model_calls"], 1)
        self.assertEqual((meta["mapped"], meta["rejected_invalid"], meta["rejected_unobserved"]), (1, 1, 1))
        self.assertEqual([u.raw_name for u in self.candidate.unmapped], ["XYZ"])

    async def test_bad_replies_preserve_original_specs_and_hide_raw_text(self):
        original = self.candidate.model_copy(deep=True)
        meta = await self.classify(['{"mappings":{"XYZ":"price_try"}}', 'private model output'])
        self.assertEqual((meta["status"], meta["reason"], meta["model_calls"]), ("failed", "invalid_json", 2))
        self.assertNotIn("private", str(meta))
        self.assertEqual(self.candidate, original)

    async def test_no_retries_for_cloud_or_connection_error(self):
        cloud = CloudConnection(mode="cloud", provider="openai", api_key="fake")
        self.assertEqual((await self.classify(["{}"], cloud))["reason"], "invalid_format")
        self.assertEqual((await self.classify([ModelUnavailable()]))["reason"], "ModelUnavailable")


class GenericListingTests(unittest.IsolatedAsyncioTestCase):
    async def discover(self, entries, html=""):
        url = "https://store.test/"
        ld = {"@type": "ItemList", "itemListElement": entries}
        page = f'<script type="application/ld+json">{json.dumps(ld)}</script>{html}'
        client = AsyncMock()
        client.get.return_value = SimpleNamespace(text=page, final_url=url, retrieved_at=utcnow())
        source = SourceConfigRecord(id="1", key="store", name="Store", base_url=url, adapter="generic")
        step = SourcePlanStep(source_key="store", adapter="generic", method="category_listing",
                              category="laptop", paths=["/"], detail_limit=3)
        results, _ = await get_adapter("generic").discover(client, source, step, RequestBudget(3))
        self.assertEqual([call.args[0] for call in client.get.await_args_list[1:]], [url + "x1"])
        return [r.name for r in results]

    async def test_excludes_category_links_but_keeps_products_without_prices(self):
        names = await self.discover([
            {"@type": "ListItem", "name": "Elektronik", "url": "/elektronik.html"},
            {"item": {"name": "Araç", "url": "/arac.html", "image": "/cars.jpg"}},
            {"item": {"@type": "Product", "name": "ThinkPad X1", "url": "/x1"}},
            {"name": "Laptop A", "url": "https://other.test/a", "sku": "A1"},
        ])
        self.assertEqual(names, ["ThinkPad X1", "Laptop A"])

    async def test_html_fallback_does_not_restore_menu_links(self):
        names = await self.discover([], '<article><a href="/sport">Spor, Outdoor</a></article>'
                                    '<article><a href="/x1">ThinkPad X1</a> 35000 TL</article>')
        self.assertEqual(names, ["ThinkPad X1"])
