from __future__ import annotations

import asyncio
import base64
from io import BytesIO
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
from PIL import Image
from fastapi.testclient import TestClient

from decimate_api.listings import listing_passages, matching_offers
from decimate_api.local_accounts import LocalAccounts
from decimate_api.main import create_app
from decimate_api.model_connection.config import CloudConnection
from decimate_api.model_connection.gateway import ModelGateway
from decimate_api.research_models import Brief, Candidate, Evidence, Requirement, Research
from decimate_api.research_store import ResearchStore
from decimate_api.scraping.adapters import get_adapter
from decimate_api.scraping.adapters.base import SourceConfigRecord, listing_from_product_jsonld
from decimate_api.scraping.attributes import canonical_attribute_key, normalize_attribute_value, parse_bool_text
from decimate_api.scraping.classifier import classify_unmapped_specs
from decimate_api.scraping.http import (
    AccessRestrictedError,
    BudgetExceededError,
    HostRateLimiter,
    NetworkFetchError,
    RequestBudget,
    RobotsDisallowedError,
    ScrapingHttpClient,
    validate_public_url,
)
from decimate_api.scraping.engine import _merge_into_existing
from decimate_api.scraping.matching import merge_normalized_candidates, same_normalized_product
from decimate_api.scraping.models import RawOffer, RawProductListing, RawSpec, SourcePlanStep
from decimate_api.scraping.normalize import normalize_listing
from decimate_api.scraping.planner import build_category_queries, plan_discovery
from decimate_api.scraping.registry import utcnow
from decimate_api.scraping.robots import RobotsPolicy


AKAKCE_ROBOTS = """User-agent: *
Disallow: /*?p2=
Disallow: /*?c=
Disallow: /*?f=
Disallow: /*?sayfa=
Allow: /arama/?q=
Allow: /televizyon.html$
Crawl-delay: 0.1
"""

CIMRI_ROBOTS = """User-agent: *
Disallow: /arama
Disallow: /arama?
Allow: /televizyon
"""


def _akakce_listing_html() -> str:
    ld = {
        "@context": "https://schema.org",
        "@type": "ItemList",
        "itemListElement": [
            {
                "@type": "ListItem",
                "position": 1,
                "url": "https://www.akakce.com/televizyon/en-ucuz-lg-oled55c4-4k-ultra-hd-55-140-ekran-uydu-alicili-webos-smart-oled-tv-fiyati,111.html",
                "item": {
                    "@type": "Product",
                    "name": "LG OLED55C4 55 inç 4K Ultra HD OLED TV",
                    "brand": {"@type": "Brand", "name": "LG"},
                    "sku": "OLED55C4",
                    "gtin13": "8806098123456",
                    "image": "https://cdn.akakce.com/lg-oled55c4.jpg",
                    "url": "https://www.akakce.com/televizyon/en-ucuz-lg-oled55c4-4k-ultra-hd-55-140-ekran-uydu-alicili-webos-smart-oled-tv-fiyati,111.html",
                    "offers": {
                        "@type": "AggregateOffer",
                        "lowPrice": 44999,
                        "priceCurrency": "TRY",
                        "offerCount": 2,
                    },
                },
            },
            {
                "@type": "ListItem",
                "position": 2,
                "url": "https://www.akakce.com/televizyon/en-ucuz-samsung-qe55s90d-55-140-ekran-4k-smart-tv-fiyati,222.html",
                "item": {
                    "@type": "Product",
                    "name": "Samsung QE55S90D 55 inç 4K Smart TV",
                    "brand": {"@type": "Brand", "name": "Samsung"},
                    "sku": "QE55S90D",
                    "image": "https://cdn.akakce.com/samsung-s90d.jpg",
                    "url": "https://www.akakce.com/televizyon/en-ucuz-samsung-qe55s90d-55-140-ekran-4k-smart-tv-fiyati,222.html",
                    "offers": {
                        "@type": "Offer",
                        "price": 42500,
                        "priceCurrency": "TRY",
                        "seller": {"@type": "Organization", "name": "Vatan"},
                    },
                },
            },
            {
                "@type": "ListItem",
                "position": 3,
                "url": "https://www.akakce.com/televizyon/en-ucuz-tcl-65c855-4k-tv-fiyati,333.html",
                "item": {
                    "@type": "Product",
                    "name": "TCL 65C855 65 inç 4K MiniLED TV",
                    "brand": {"@type": "Brand", "name": "TCL"},
                    "sku": "65C855",
                    "url": "https://www.akakce.com/televizyon/en-ucuz-tcl-65c855-4k-tv-fiyati,333.html",
                    "offers": {
                        "@type": "Offer",
                        "price": 75000,
                        "priceCurrency": "TRY",
                        "seller": {"@type": "Organization", "name": "Teknosa"},
                    },
                },
            },
        ],
    }
    return f"<html><head><script type='application/ld+json'>{json.dumps(ld)}</script></head><body><h1>Televizyon</h1></body></html>"


def _akakce_detail_lg_html() -> str:
    ld = {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": "LG OLED55C4 55 inç 4K Ultra HD OLED TV",
        "brand": {"@type": "Brand", "name": "LG"},
        "sku": "OLED55C4",
        "gtin13": "8806098123456",
        "offers": [
            {"@type": "Offer", "price": 44999, "priceCurrency": "TRY", "seller": {"@type": "Organization", "name": "Mediamarkt"}},
            {"@type": "Offer", "price": 46500, "priceCurrency": "TRY", "seller": {"@type": "Organization", "name": "Hepsiburada"}},
        ],
        "review": [{"@type": "Review", "reviewBody": "OLED55C4 ekran titriyor.",
                    "url": "https://www.akakce.com/yorum/lg-oled55c4-review-1.html"}],
    }
    return f"""
    <html>
      <head><script type='application/ld+json'>{json.dumps(ld)}</script></head>
      <body>
        <h1>LG OLED55C4</h1>
        <table>
          <tr><th>Ekran Boyutu</th><td>55 inç</td></tr>
          <tr><th>Çözünürlük</th><td>4K Ultra HD</td></tr>
          <tr><th>Yenileme Hızı</th><td>120 Hz</td></tr>
          <tr><th>Panel Tipi</th><td>OLED</td></tr>
        </table>
      </body>
    </html>
    """


def _akakce_detail_samsung_html() -> str:
    # Missing refresh_rate intentionally -> deterministic evaluator keeps it Pending
    ld = {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": "Samsung QE55S90D 55 inç 4K Smart TV",
        "brand": {"@type": "Brand", "name": "Samsung"},
        "sku": "QE55S90D",
        "offers": {"@type": "Offer", "price": 42500, "priceCurrency": "TRY", "seller": {"@type": "Organization", "name": "Vatan"}},
    }
    return f"""
    <html>
      <head><script type='application/ld+json'>{json.dumps(ld)}</script></head>
      <body>
        <table>
          <tr><th>Ekran Boyutu</th><td>55 inç</td></tr>
          <tr><th>Çözünürlük</th><td>4K Ultra HD</td></tr>
          <tr><th>Panel Tipi</th><td>QD-OLED</td></tr>
        </table>
      </body>
    </html>
    """


def _cimri_next_data_html() -> str:
    next_data = {
        "props": {
            "pageProps": {
                "products": [
                    {
                        "id": "cm-1",
                        "title": "LG OLED55C4 55 inç 4K OLED TV",
                        "brand": "LG",
                        "model": "OLED55C4",
                        "url": "/televizyon/en-ucuz-lg-oled55c4-fiyatlari,901",
                        "minPrice": 45200,
                        "specs": {"Yenileme Hızı": "120 Hz", "Ekran Boyutu": "55 inç"},
                    }
                ]
            }
        }
    }
    return f"<html><head><script id='__NEXT_DATA__' type='application/json'>{json.dumps(next_data)}</script></head><body></body></html>"


def _custom_shop_html() -> str:
    ld = {
        "@context": "https://schema.org",
        "@type": "ItemList",
        "itemListElement": [
            {
                "@type": "ListItem",
                "position": 1,
                "url": "https://shop.example.test/products/lg-oled55c4",
                "item": {
                    "@type": "Product",
                    "name": "LG OLED55C4 55 inç 4K OLED TV",
                    "brand": {"@type": "Brand", "name": "LG"},
                    "sku": "OLED55C4",
                    "gtin13": "8806098123456",
                    "offers": {"@type": "Offer", "price": 45500, "priceCurrency": "TRY", "seller": {"@type": "Organization", "name": "ExampleShop"}},
                },
            }
        ],
    }
    return f"""
    <html>
      <head><script type='application/ld+json'>{json.dumps(ld)}</script></head>
      <body>
        <table>
          <tr><th>Refresh rate</th><td>120 Hz</td></tr>
        </table>
      </body>
    </html>
    """


def _mock_transport_handler(request: httpx.Request) -> httpx.Response:
    url = str(request.url)
    host = (request.url.host or "").lower()

    if host == "www.sikayetvar.com":
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        if request.url.path == "/onvo/55vq90f3ua":
            return httpx.Response(410)
        link = "https://www.sikayetvar.com/lg/screen-complaint"
        if request.url.path == "/lg/oled55c4":
            articles = [{"@type": "Article", "url": link}, {"@type": "Article", "url": link + "-other"}]
        elif url in (link, link + "-other"):
            code = "OLED55C4" if url == link else "OLED55C42"
            articles = [{"@type": "Article", "url": url, "text": f"{code} ekran titriyor."}]
        else:
            return httpx.Response(404)
        return httpx.Response(200, text=f"<script type='application/ld+json'>{json.dumps(articles)}</script>")

    if host == "www.akakce.com":
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=AKAKCE_ROBOTS)
        if request.url.path == "/televizyon.html" or request.url.path.startswith("/arama"):
            return httpx.Response(200, text=_akakce_listing_html(), headers={"content-type": "text/html"})
        if "lg-oled55c4" in url:
            return httpx.Response(200, text=_akakce_detail_lg_html(), headers={"content-type": "text/html"})
        if "samsung-qe55s90d" in url:
            return httpx.Response(200, text=_akakce_detail_samsung_html(), headers={"content-type": "text/html"})
        if "tcl-65c855" in url:
            return httpx.Response(200, text="<html><body><table><tr><th>Ekran Boyutu</th><td>65 inç</td></tr></table></body></html>", headers={"content-type": "text/html"})

    if host == "www.cimri.com":
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=CIMRI_ROBOTS)
        if "restricted" in url:
            return httpx.Response(403, text="<html><title>Attention Required | Cloudflare</title></html>")
        return httpx.Response(200, text=_cimri_next_data_html(), headers={"content-type": "text/html"})

    if host == "shop.example.test":
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /\n")
        return httpx.Response(200, text=_custom_shop_html(), headers={"content-type": "text/html"})

    if host == "restricted.example.test":
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /\n")
        return httpx.Response(403, text="<html><body>Verify you are human captcha</body></html>")

    if host == "tempbusy.example.test":
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /\n")
        return httpx.Response(503, text="Service Temporarily Unavailable")

    if host == "amazoncheck.example.test":
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /\n")
        return httpx.Response(200, text="<html><body>To discuss automated access to Amazon data please contact api-services-support@amazon.com</body></html>")

    if host in ("api.amazon.com", "api.amazon.co.uk") and request.url.path == "/auth/o2/token":
        return httpx.Response(200, json={"access_token": "test-creators-token", "expires_in": 3600})

    if host == "creatorsapi.amazon":
        return httpx.Response(
            200,
            json={
                "searchResult": {
                    "items": [
                        {
                            "asin": "B0AMAZON01",
                            "detailPageURL": "https://www.amazon.com.tr/dp/B0AMAZON01",
                            "itemInfo": {
                                "title": {"displayValue": "LG OLED55C4 55 inç 4K Smart TV"},
                                "byLineInfo": {"brand": {"displayValue": "LG"}},
                                "technicalInfo": {
                                    "formats": {"displayValues": ["OLED"]},
                                },
                            },
                            "offersV2": {
                                "listings": [
                                    {
                                        "price": {"money": {"amount": 44800, "currency": "TRY"}},
                                        "merchantInfo": {"name": "Amazon.com.tr"},
                                    }
                                ]
                            },
                        }
                    ]
                }
            },
        )

    if host == "www.amazon.com.tr" and request.url.path == "/robots.txt":
        return httpx.Response(200, text="User-agent: *\nAllow: /\n")
    if host == "www.amazon.com.tr" and request.url.path == "/s":
        return httpx.Response(
            200,
            text=(
                '<div data-asin="B0AMZTV055" data-component-type="s-search-result">'
                '<h2><span>LG OLED55C4 55 inç 4K Smart TV</span></h2>'
                '<a href="/lg-oled55c4/dp/B0AMZTV055">Link</a>'
                '<img class="s-image" src="https://m.media-amazon.com/images/I/oled.jpg" />'
                '<span class="a-offscreen">45.500,00 TL</span>'
                '</div>'
            ),
            headers={"content-type": "text/html"},
        )
    if host == "www.amazon.com.tr" and "/dp/" in request.url.path:
        return httpx.Response(
            200,
            text='<html><body><div id="availability"><span>Stokta var</span></div></body></html>',
            headers={"content-type": "text/html"},
        )

    return httpx.Response(404, text="Not Found")


class RobotsAndHttpTests(unittest.IsolatedAsyncioTestCase):
    async def test_gone_review_page_is_recorded_as_unavailable(self) -> None:
        client = ScrapingHttpClient(transport=httpx.MockTransport(_mock_transport_handler))
        with self.assertRaises(AccessRestrictedError) as caught:
            await client.get("https://www.sikayetvar.com/onvo/55vq90f3ua",
                             allowed_hosts={"www.sikayetvar.com"}, budget=RequestBudget(2))
        self.assertEqual(caught.exception.status, 410)

    def test_robots_longest_match_and_wildcards(self) -> None:
        akakce_policy = RobotsPolicy(AKAKCE_ROBOTS, "DeciMateBot")
        dec = akakce_policy.check("https://www.akakce.com/televizyon.html")
        self.assertTrue(dec.allowed)
        self.assertEqual(dec.crawl_delay, 0.1)
        self.assertTrue(akakce_policy.check("https://www.akakce.com/arama/?q=oled+tv").allowed)
        self.assertFalse(akakce_policy.check("https://www.akakce.com/televizyon.html?p2=50000").allowed)
        self.assertFalse(akakce_policy.check("https://www.akakce.com/laptop.html?c=10").allowed)

        cimri_policy = RobotsPolicy(CIMRI_ROBOTS, "DeciMateBot")
        self.assertTrue(cimri_policy.check("https://www.cimri.com/televizyon").allowed)
        self.assertFalse(cimri_policy.check("https://www.cimri.com/arama?q=oled").allowed)

    def test_ssrf_guard_rejects_private_and_loopback_urls(self) -> None:
        for bad in (
            "http://127.0.0.1:8080/admin",
            "http://localhost/api",
            "http://169.254.169.254/latest/meta-data",
            "http://10.0.0.1/",
            "ftp://example.com/file",
            "https://user:pass@www.akakce.com/televizyon.html",
        ):
            with self.assertRaises(NetworkFetchError, msg=bad):
                validate_public_url(bad, skip_dns=True)

        with self.assertRaises(NetworkFetchError):
            validate_public_url("https://other.test/page", allowed_hosts={"www.akakce.com"}, skip_dns=True)

    async def test_http_client_budget_robots_and_access_restriction(self) -> None:
        transport = httpx.MockTransport(_mock_transport_handler)
        sleeps: list[float] = []

        async def record_sleep(d: float) -> None:
            sleeps.append(d)

        client = ScrapingHttpClient(limiter=HostRateLimiter(), transport=transport, sleep=record_sleep)
        budget = RequestBudget(2)

        with self.assertRaises(RobotsDisallowedError):
            await client.get(
                "https://www.akakce.com/televizyon.html?p2=40000",
                allowed_hosts={"www.akakce.com"},
                min_interval=0.0,
                budget=budget,
            )

        res = await client.get(
            "https://www.akakce.com/televizyon.html",
            allowed_hosts={"www.akakce.com"},
            min_interval=0.05,
            budget=budget,
        )
        self.assertEqual(res.status, 200)

        with self.assertRaises(AccessRestrictedError):
            await client.get(
                "https://restricted.example.test/products",
                allowed_hosts={"restricted.example.test"},
                min_interval=0.0,
                budget=budget,
            )

        # Budget should now be exhausted (2 requests taken: akakce.html + restricted.example.test)
        with self.assertRaises(BudgetExceededError):
            await client.get(
                "https://shop.example.test/list",
                allowed_hosts={"shop.example.test"},
                min_interval=0.0,
                budget=budget,
            )


class AdapterPlannerNormalizationTests(unittest.IsolatedAsyncioTestCase):
    def test_unparsed_detail_does_not_retire_existing_source_evidence(self) -> None:
        from decimate_api.scraping.adapters.akakce import AkakceAdapter
        item = RawProductListing(source_key="akakce", source_name="Akakçe", name="TV",
                                 url="https://www.akakce.com/tv", page_url="https://www.akakce.com/list",
                                 retrieved_at=utcnow())
        source = SourceConfigRecord(id="akakce", key="akakce", name="Akakçe",
                                    base_url="https://www.akakce.com", adapter="akakce")
        merged = AkakceAdapter()._merge_detail(item, "<html>Challenge</html>", item.url, utcnow(), source)
        self.assertEqual(merged.detail_level, "listing")

    def test_refreshed_detail_replaces_old_price_evidence(self) -> None:
        def price(identifier: str, value: int, host: str) -> Evidence:
            return Evidence(id=identifier, field="price_try", value=value, mode="live",
                            verification="verified", source_label="Shop",
                            source_url=f"https://{host}/tv", quote=f"{value} TL", checked_at=utcnow())
        existing = Candidate(id="tv", name="TV", model_code="TV-55", note="",
                             evidence=[price("old", 10000, "a.example")])
        incoming = Candidate(id="tv", name="TV", model_code="TV-55", note="",
                             evidence=[price("new", 12000, "a.example")])
        _merge_into_existing(existing, incoming, ["a.example"])
        self.assertEqual([(item.id, item.value) for item in existing.evidence], [("new", 12000)])

    async def test_fiyatgetir_adapter_registered_and_removed_absent(self) -> None:
        self.assertIsNone(get_adapter("cimri"))
        self.assertIsNone(get_adapter("sephora_tr"))
        self.assertIsNotNone(get_adapter("fiyatgetir"))
        self.assertIsNotNone(get_adapter("akakce"))

    def test_product_page_reviews_become_attributable_live_documents(self) -> None:
        listing = listing_from_product_jsonld([{
            "@type": "Product", "name": "TCL 55P7L TV", "brand": {"name": "TCL"},
            "model": "55P7L", "url": "https://shop.example/tcl-55p7l",
            "review": [
                {"@type": "Review", "reviewBody": "Kurulumu kolay.", "url": "/reviews/one"},
                {"@type": "Review", "reviewBody": "Menüler hızlı."},
            ],
        }], source_key="shop", source_name="Shop", page_url="https://shop.example/tcl-55p7l",
        retrieved_at=utcnow())
        assert listing is not None
        self.assertEqual(len(listing.reviews), 2)
        normalized = normalize_listing(listing, "source")
        self.assertEqual([doc.kind for doc in normalized.reviews], ["review", "review"])
        self.assertTrue(all(doc.mode == "live" for doc in normalized.reviews))
        self.assertEqual(str(normalized.reviews[0].source_url), "https://shop.example/reviews/one")
        self.assertIn("#review-2", str(normalized.reviews[1].source_url))

    def test_amazon_sibling_models_keep_distinct_ratings(self):
        def laptop(asin, variant, rating):
            url = f"https://www.amazon.com.tr/dp/{asin}"
            raw = RawProductListing(source_key="amazon_tr", source_name="Amazon Türkiye",
                                    name=f"ASUS Vivobook Go E1504FA-{variant}", model_code=asin,
                                    url=url, page_url=url, retrieved_at=utcnow(), average_rating=rating)
            return normalize_listing(raw, "amazon_tr")

        first = laptop("B0HPW2N7GV", "BQ5647", 4.1)
        second = laptop("B09B2G82T5", "BQ4417W", 3.5)
        merged, duplicates, _ = merge_normalized_candidates([first, second])
        self.assertEqual(duplicates, 0)
        self.assertEqual([c.average_review_rating for c in merged], [4.1, 3.5])
        self.assertEqual([c.ratings[0].model_code for c in merged], ["B0HPW2N7GV", "B09B2G82T5"])

    def test_product_page_reviews_exclude_other_variants(self) -> None:
        listing = listing_from_product_jsonld([{
            "@type": "Product", "@id": "https://shop.example/tv#55", "name": "TV 55",
            "model": "TV-55", "url": "https://shop.example/tv",
            "review": [
                {"reviewBody": "Wrong size", "itemReviewed": {"model": "TV-65"}},
                {"reviewBody": "Right size", "itemReviewed": {"model": "TV-55"}},
                {"reviewBody": "Wrong product", "itemReviewed": {"@id": "https://shop.example/tv#65"}},
                {"reviewBody": "Right product", "itemReviewed": {"@id": "https://shop.example/tv#55"}},
            ],
        }], source_key="shop", source_name="Shop", page_url="https://shop.example/tv",
        retrieved_at=utcnow())
        assert listing is not None
        self.assertEqual([review.text for review in listing.reviews], ["Right size", "Right product"])

    def test_numeric_aggregator_sku_is_not_the_manufacturer_model(self) -> None:
        for title, brand, sku, expected in (
            ("TCL 55P7L Premium 55 inch TV", "TCL", "1363667924", "55P7L"),
            ("Onvo 55VQ90F3UA 55 inch TV", "Onvo", "1308813925", "55VQ90F3UA"),
            ("Generic 55 inch TV", "Generic", "12345678", None),
        ):
            raw = RawProductListing(source_key="akakce", source_name="Akakçe", name=title,
                                    brand=brand, model_code=sku, url="https://example.com/item",
                                    page_url="https://example.com/item", retrieved_at=utcnow())
            self.assertEqual(normalize_listing(raw, "source").model_code, expected)

    async def test_amazon_ratings_survive_unavailable_reviews(self) -> None:
        src = SourceConfigRecord(id="a", key="amazon_tr", name="Amazon Türkiye",
                                 base_url="https://www.amazon.com.tr", adapter="amazon_tr")
        adapter = get_adapter("amazon_tr")
        with patch.dict(os.environ, {"DECIMATE_AMAZON_CREATORS_CREDENTIAL_ID": ""}):
            step = adapter.plan_step(src, Brief(category="television"), ["TV"], 1)

        def handler(request):
            if request.url.path == "/s":
                return httpx.Response(200, text=_mock_transport_handler(request).text +
                                      '<span class="a-icon-alt">5 yıldız üzerinden 4,3</span>'
                                      '<a aria-label="1.250 derecelendirme"></a>')
            if "/product-reviews/" in request.url.path:
                return httpx.Response(status)
            return _mock_transport_handler(request)

        for status, reason in [(403, "access_restricted"), (404, "404")]:
            with self.subTest(status=status):
                client = ScrapingHttpClient(transport=httpx.MockTransport(handler), sleep=lambda _: None)
                self.addAsyncCleanup(client.aclose)
                items, notes = await adapter.discover(client, src, step, RequestBudget(3))
                self.assertIn(reason, notes[-1])
                item, = items
                self.assertEqual((item.average_rating, item.review_count), (4.3, 1250))
                self.assertEqual(item.reviews, [])
                self.assertIsNone(normalize_listing(item, "a").review_summary)

    async def test_adapters_and_amazon_credentials_gate(self) -> None:
        transport = httpx.MockTransport(_mock_transport_handler)
        client = ScrapingHttpClient(transport=transport, sleep=lambda _: None)

        akakce = get_adapter("akakce")
        assert akakce is not None
        ak_src = SourceConfigRecord(
            id="s1",
            key="akakce",
            name="Akakçe",
            base_url="https://www.akakce.com",
            adapter="akakce",
            categories=["television"],
            access_method="html_public",
        )
        ak_test = await akakce.test_connection(client, ak_src, category="television")
        self.assertTrue(ak_test["ok"])
        self.assertGreaterEqual(ak_test["listings_found"], 3)

        amazon = get_adapter("amazon_tr")
        assert amazon is not None
        amz_src = SourceConfigRecord(
            id="s3",
            key="amazon_tr",
            name="Amazon Türkiye",
            base_url="https://www.amazon.com.tr",
            adapter="amazon_tr",
            categories=["television"],
            access_method="official_api",
        )
        with patch.dict(os.environ, {}, clear=False):
            for k in ("DECIMATE_AMAZON_CREATORS_CREDENTIAL_ID", "DECIMATE_AMAZON_CREATORS_CREDENTIAL_SECRET", "DECIMATE_AMAZON_PARTNER_TAG"):
                os.environ.pop(k, None)
            html_mode = await amazon.test_connection(client, amz_src, category="television")
            self.assertTrue(html_mode["ok"])
            self.assertEqual(html_mode["status"], "operational")
            self.assertEqual(html_mode["mode"], "public_html")
            self.assertEqual(html_mode["listings_found"], 1)

        with patch.dict(
            os.environ,
            {
                "DECIMATE_AMAZON_CREATORS_CREDENTIAL_ID": "cid",
                "DECIMATE_AMAZON_CREATORS_CREDENTIAL_SECRET": "csec",
                "DECIMATE_AMAZON_PARTNER_TAG": "decimate-21",
            },
        ):
            brief = Brief(category="television", budget_try=50000, preferences=["OLED"])
            step = amazon.plan_step(amz_src, brief, ["OLED TV"], 3)
            assert step is not None
            amz_items, _ = await amazon.discover(client, amz_src, step, RequestBudget(4))
            self.assertEqual(len(amz_items), 1)
            self.assertEqual(amz_items[0].offers[0].price, 44800.0)
            self.assertEqual(amz_items[0].offers[0].seller, "Amazon.com.tr")

        self.assertIsNone(get_adapter("cimri"))
        self.assertIsNone(get_adapter("sephora_tr"))

    def test_planner_multilingual_normalization_and_matching(self) -> None:
        self.assertEqual(canonical_attribute_key("Yenileme Hızı"), "refresh_rate")
        self.assertEqual(canonical_attribute_key("Screen Refresh Frequency"), "refresh_rate")
        self.assertEqual(canonical_attribute_key("Çözünürlük"), "resolution")
        self.assertEqual(canonical_attribute_key("Ekran Boyutu"), "screen_inches")
        self.assertIsNone(canonical_attribute_key("Ekran Yansıtma"))
        self.assertIsNone(canonical_attribute_key("Screen Mirroring"))
        self.assertEqual(parse_bool_text("Evet"), True)
        self.assertEqual(parse_bool_text("Yok"), False)
        disp, scalar, unit = normalize_attribute_value("refresh_rate", "120Hz")
        self.assertEqual(disp, "120 Hz")
        self.assertEqual(scalar, 120.0)
        self.assertEqual(unit, "Hz")
        for key, raw, expected in (("width", "1224 mm", "122.4 cm"),
                                   ("height", "763 mm", "76.3 cm"),
                                   ("depth", "274 mm", "27.4 cm")):
            self.assertEqual(normalize_attribute_value(key, raw)[0], expected)

        for cat, req_text in (
            ("television", "55 inç OLED TV"),
            ("laptop", "32 GB RAM 1 TB SSD laptop"),
            ("smartphone", "256 GB telefon"),
            ("headphones", "ANC kulaklık"),
        ):
            queries = build_category_queries(Brief(category=cat, preferences=[req_text]))
            self.assertTrue(queries, msg=cat)

        now_dt = utcnow()
        sources = [
            SourceConfigRecord(id="1", key="akakce", name="Akakçe", base_url="https://www.akakce.com", adapter="akakce", enabled=True, categories=["television", "laptop"]),
            SourceConfigRecord(id="2", key="disabled", name="Disabled", base_url="https://d.test", adapter="generic", enabled=False, categories=["television"]),
            SourceConfigRecord(id="3", key="amazon_tr", name="Amazon", base_url="https://www.amazon.com.tr", adapter="amazon_tr", enabled=True, categories=["television"]),
        ]
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("DECIMATE_AMAZON_CREATORS_CREDENTIAL_ID", None)
            plan = plan_discovery(Brief(category="television", budget_try=50000), sources, now=now_dt)
        self.assertEqual([s.source_key for s in plan.steps], ["akakce", "amazon_tr"])
        self.assertEqual(plan.steps[1].method, "keyword_search")
        self.assertEqual(plan.steps[1].scraping_strategy, "site_specific")
        reasons = {s.source_key: s.reason for s in plan.skipped}
        self.assertEqual(reasons["disabled"], "disabled")

        # Variant guard: 55 inch vs 65 inch with similar names must NOT merge
        tv55 = normalize_listing(
            RawProductListing(
                source_key="akakce",
                source_name="Akakçe",
                url="https://www.akakce.com/tv-55",
                page_url="https://www.akakce.com/tv-55",
                name="LG OLED55C4 55 inç TV",
                brand="LG",
                model_code="OLED55C4",
                specs=[RawSpec(label="Yenileme Hızı", value="120 Hz")],
                offers=[RawOffer(price=45000, seller="A", url="https://www.akakce.com/tv-55")],
                retrieved_at=now_dt,
            ),
            "1",
        )
        tv55_second = normalize_listing(
            RawProductListing(
                source_key="fiyatgetir",
                source_name="Fiyatgetir",
                url="https://fiyatgetir.com/p/tv-55",
                page_url="https://fiyatgetir.com/p/tv-55",
                name="LG OLED55C4 55 inç 4K TV",
                brand="LG",
                model_code="OLED55C4",
                specs=[RawSpec(label="Refresh rate", value="144 Hz")],
                offers=[RawOffer(price=45500, seller="Teknosa", url="https://www.teknosa.com/lg-oled55c4-p-1")],
                retrieved_at=now_dt,
            ),
            "2",
        )
        tv65 = normalize_listing(
            RawProductListing(
                source_key="fiyatgetir",
                source_name="Fiyatgetir",
                url="https://fiyatgetir.com/p/tv-65",
                page_url="https://fiyatgetir.com/p/tv-65",
                name="LG OLED65C4 65 inç TV",
                brand="LG",
                model_code="OLED65C4",
                offers=[RawOffer(price=65000, seller="Teknosa", url="https://www.teknosa.com/lg-oled65c4-p-2")],
                retrieved_at=now_dt,
            ),
            "2",
        )
        self.assertTrue(same_normalized_product(tv55, tv55_second))
        self.assertFalse(same_normalized_product(tv55, tv65))
        merged, dupes, conflicts = merge_normalized_candidates([tv55, tv55_second, tv65])
        self.assertEqual(len(merged), 2)
        self.assertEqual(dupes, 1)
        self.assertEqual(conflicts, 1)

    async def test_ai_classifier_strict_hallucination_guard(self) -> None:
        now_dt = utcnow()
        cand = normalize_listing(
            RawProductListing(
                source_key="akakce",
                source_name="Akakçe",
                url="https://www.akakce.com/laptop-1",
                page_url="https://www.akakce.com/laptop-1",
                name="Lenovo ThinkPad X1",
                specs=[RawSpec(label="Tazeleme Oranı", value="120 Hz")],
                retrieved_at=now_dt,
            ),
            "s1",
        )
        self.assertEqual(len(cand.unmapped), 1)

        class FakeGateway:
            async def complete(self, connection, system_prompt, user_prompt, max_tokens=1200):
                return json.dumps(
                    {
                        "mappings": [
                            {"raw_label": "Tazeleme Oranı", "classification": "spec", "canonical_key": "refresh_rate"},
                            {"raw_label": "Made Up Spec", "classification": "spec", "canonical_key": "ram_gb"},
                        ]
                    }
                )

        conn = CloudConnection(mode="cloud", provider="openai", model="gpt-4o-mini", api_key="secret-key")
        used, meta = await classify_unmapped_specs(FakeGateway(), conn, "laptop", [], [cand])
        self.assertTrue(used)
        self.assertEqual(meta["mapped"], 1)
        self.assertEqual(meta["rejected_unobserved"], 1)
        inferred = [s for s in cand.specs if s.key == "refresh_rate"]
        self.assertEqual(len(inferred), 1)
        self.assertEqual(inferred[0].verification, "inferred")
        self.assertEqual(inferred[0].normalized_value, 120.0)


class DiscoveryE2EAndAdminTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp_dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db_path = tmp_dir / "decimate.sqlite3"
        self.handler = _mock_transport_handler
        transport = httpx.MockTransport(lambda req: self.handler(req))
        self.app = create_app(
            self.db_path,
            http_client_factory=lambda: ScrapingHttpClient(limiter=HostRateLimiter(), transport=transport, sleep=lambda _: None),
        )
        origin = "http://localhost:5173"
        self.customer = self.enterContext(TestClient(self.app, base_url=origin, client=("127.0.0.1", 50001)))
        self.admin = self.enterContext(TestClient(self.app, base_url=origin, client=("127.0.0.1", 50000)))
        self.accounts = LocalAccounts(self.db_path.with_suffix(".accounts.sqlite3"))

        self.customer.post("/api/account/register", json={"username": "shopper1", "password": "shopper-password-123"})
        self.customer.post("/api/account/login", json={"username": "shopper1", "password": "shopper-password-123"})

        code = self.accounts.prepare_admin_setup("operator1")
        self.assertEqual(
            self.admin.post(
                "/api/account/admin-setup",
                json={"username": "operator1", "password": "admin-password-123", "code": code},
            ).status_code,
            201,
        )

    def tearDown(self) -> None:
        pass

    def _poll_discovery(self, research_id: str) -> dict:
        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline:
            r = self.customer.get(f"/api/research/{research_id}/discovery")
            self.assertEqual(r.status_code, 200)
            body = r.json()
            status = body["research"]["discovery_status"]
            if status in ("completed", "failed"):
                return body
            time.sleep(0.05)
        self.fail("Timed out waiting for background discovery job to finish.")

    def test_secondhand_listing_is_private_by_default(self) -> None:
        image = BytesIO()
        Image.new("RGB", (80, 60)).save(image, "PNG")
        offer = {"title": "Personal laptop", "category": "laptop", "condition": "Good", "price": 10000}
        path = "/api/listings"
        guest = self.enterContext(TestClient(self.app, base_url="http://localhost:5173", client=("127.0.0.1", 50004)))
        response = self.admin.post(path, json={"offer": offer, "photo": base64.b64encode(image.getvalue()).decode()})
        self.assertEqual(response.status_code, 201, response.text)
        identifier = response.json()["id"]
        detail = f"{path}?listing={identifier}"
        photo = f"{path}/{identifier}/photo"
        action = f"{path}/{identifier}/library/"
        for viewer in (guest, self.customer):
            with self.subTest(viewer=viewer):
                self.assertEqual(viewer.get(path).json()["items"], [])
                self.assertEqual(viewer.get(detail).json()["items"], [])
                self.assertEqual(viewer.get(photo).status_code, 404)
                self.assertEqual(viewer.put(action + "save").status_code, 404)
                self.assertEqual(viewer.put(action + "view").status_code, 404)
                self.assertEqual(viewer.get(path + "/library").json(), {"recent": [], "saved": []})
        item = self.admin.get(detail).json()["items"][0]
        self.assertTrue(item["mine"])
        self.assertFalse(item["shared"])
        self.assertEqual(self.admin.get(photo).status_code, 200)
        self.assertEqual(self.admin.put(action + "save").status_code, 204)
        self.assertEqual(self.admin.get(path + "/library").json()["saved"], [item])

    def test_legacy_secondhand_listing_becomes_private_in_saved_research(self) -> None:
        image = BytesIO()
        Image.new("RGB", (80, 60)).save(image, "PNG")
        offer = {"title": "Legacy laptop", "category": "laptop", "condition": "Good", "price": 10000,
                 "model_code": "LEGACY-10"}
        path = "/api/listings"
        response = self.admin.post(path, json={"offer": offer, "photo": base64.b64encode(image.getvalue()).decode(),
                                               "shared": True})
        self.assertEqual(response.status_code, 201, response.text)
        identifier = response.json()["id"]
        self.assertEqual(self.customer.put(f"{path}/{identifier}/library/save").status_code, 204)

        store = ResearchStore(self.db_path)
        self.addCleanup(store.close)
        owner = self.customer.get("/api/account/session").json()["account"]["id"]
        state = Research(request="Find a laptop", brief=Brief(category="laptop"), confirmed=True)
        state.candidates = matching_offers(store.engine, state, owner)
        self.assertEqual([c.listing_id for c in state.candidates], [identifier])
        state.candidates[0].on_shortlist = True
        state.selection = state.candidates[0].id
        store.create(state, owner)
        store.save(state, 1, owner, sources=listing_passages(state, "http://localhost:5173"))
        self.assertTrue(store.list_passages(state.id, owner, offer["model_code"]))

        with store.engine.begin() as conn:
            conn.exec_driver_sql("ALTER TABLE secondhand_listing DROP COLUMN shared")
            conn.exec_driver_sql("ALTER TABLE secondhand_listing DROP COLUMN withdrawn")
        store.start()

        self.assertEqual(self.customer.get(path).json()["items"], [])
        self.assertEqual(self.customer.get(path + "/library").json()["saved"], [])
        self.assertEqual(self.admin.get(path).json()["items"][0]["id"], identifier)
        saved = self.customer.get(f"/api/research/{state.id}").json()
        self.assertEqual(saved["candidates"], [])
        self.assertIsNone(saved["selection"])
        self.assertEqual(store.list_passages(state.id, owner, offer["model_code"]), [])
        self.assertEqual(store.document_counts(state.id), {})
        self.assertEqual(matching_offers(store.engine, state.model_copy(update={"candidates": []}), owner), [])
        self.assertEqual(self.admin.delete(f"{path}/{identifier}").status_code, 204)
        self.assertEqual(self.customer.get(f"/api/research/{state.id}").json()["candidates"], [])
        self.assertEqual(store.list_passages(state.id, owner, offer["model_code"]), [])

    def test_amazon_review_page_discovery_and_recheck(self) -> None:
        for src in self.admin.get("/api/admin/scraping/sources").json()["sources"]:
            if src["key"] != "amazon_tr":
                self.admin.patch(f"/api/admin/scraping/sources/{src['id']}", json={"enabled": False})

        body = "Ekran çok güzel."
        def handler(request):
            if "/dp/" in request.url.path:
                return httpx.Response(200, text=(
                    '<span id="acrPopover" title="5 yıldız üzerinden 4,4"></span>'
                    '<span id="acrCustomerReviewText">(42)</span><div id="customerReviews"></div>'
                ))
            if request.url.path == "/product-reviews/B0AMZTV055":
                return httpx.Response(200, text=f"""
                    <li id="R123" data-hook="review">
                      <i data-hook="review-star-rating">5 yıldız üzerinden 5,0</i>
                      <span data-hook="review-body"><span>{body}</span></span> Helpful
                    </li>
                    <li data-hook="review"><div data-hook="review-body">{body}</div></li>
                    <li data-hook="review"><a data-hook="format-strip" href="/dp/B000000099">65 inç</a>
                      <span data-hook="review-body">Different model</span></li>
                """)
            return _mock_transport_handler(request)

        self.handler = handler
        created = self.customer.post("/api/research", json={"request": "I want a TV for 50000 TL"}).json()
        rid = created["id"]
        path = f"/api/research/{rid}"
        self.assertEqual(self.customer.put(path + "/brief", json=created["brief"]).status_code, 200)
        with patch.dict(os.environ, {"DECIMATE_AMAZON_CREATORS_CREDENTIAL_ID": ""}):
            self.assertEqual(self.customer.post(path + "/discover").status_code, 202)
            result = self._poll_discovery(rid)["research"]
        self.assertEqual(result["discovery_status"], "completed")
        tv, = result["candidates"]
        self.assertEqual(tv["average_review_rating"], 4.4)
        self.assertEqual(tv["review_count"], 42)
        self.assertIn("1 collected review", tv["review_summary"])
        hits = self.customer.get(path + "/passages/search", params={
            "model_code": tv["model_code"], "kind": "rating", "q": "puanı kaç?",
        }).json()
        rating, = hits
        self.assertIn("4.4/5 (42 ratings)", rating["text"])
        self.assertEqual(rating["candidate_id"], tv["id"])
        self.assertEqual(rating["source_url"], "https://www.amazon.com.tr/lg-oled55c4/dp/B0AMZTV055")

        def docs():
            passages = self.customer.get(path + "/passages", params={"model_code": tv["model_code"]}).json()
            return [(p["source_url"], p["mode"], p["text"]) for p in passages if p["kind"] == "review"]

        url = "https://www.amazon.com.tr/product-reviews/B0AMZTV055#R123"
        self.assertEqual(docs(), [(url, "live", body)])
        body = "Ekran çok güzel. Ses de iyi."
        self.assertEqual(self.customer.post(path + f"/candidates/{tv['id']}/recheck").status_code, 200)
        self.assertEqual(docs(), [(url, "live", body)])

        upload = path + f"/candidates/{tv['id']}/review-pages"
        page = {"url": "https://www.amazon.com.tr/dp/B0AMZTV055?tag=example",
                "html": '<div data-hook="review" id="R2"><span data-hook="review-body">Nice picture.</span></div>'}
        self.assertEqual(self.customer.post(upload, json=page).status_code, 200)
        self.assertIn(("https://www.amazon.com.tr/dp/B0AMZTV055#R2", "manual", "Nice picture."), docs())
        page["url"] = "https://www.amazon.com.tr/dp/B0AMZTV066"
        self.assertEqual(self.customer.post(upload, json=page).status_code, 422)

    def test_secondhand_photo_review_discovery_chat_and_withdrawal(self) -> None:
        image = BytesIO()
        Image.new("RGB", (80, 60)).save(image, "PNG")
        photo = {"photo": base64.b64encode(image.getvalue()).decode()}
        seller = self.admin
        draft = {"title": "LG", "category": "television", "model_code": "OLED55C4",
                 "attributes": [{"name": "Panel", "value": "OLED"}]}
        offer = {**draft, "title": "LG 55 used", "condition": "Good", "price": 25500}
        publish = {**photo, "offer": offer, "shared": True}
        path = "/api/listings"
        guest = self.enterContext(TestClient(self.app, base_url="http://localhost:5173", client=("127.0.0.1", 50004)))
        self.assertEqual(guest.post(path, json=publish).status_code, 401)
        self.assertEqual(seller.post(path, json={**publish, "photo": "bad"}).status_code, 422)
        self.assertEqual(seller.post(path + "/analyze", json=photo).status_code, 409)
        conn = {"mode": "local", "base_url": "http://127.0.0.1:8001/v1", "model": "test"}
        session = "/api/agent-model/session"
        objects = ["red triangle", "blue square", "orange circle"]
        with patch("decimate_api.model_connection.vision.challenge", return_value=("sample", objects)), patch.object(
            ModelGateway, "complete", new_callable=AsyncMock,
            side_effect=["OK", "OK", json.dumps({"objects": objects}), json.dumps(draft)],
        ) as model:
            primary = seller.post(session, json=conn).json()
            vision = seller.post(session + "?role=vision", json={**conn, "model": "camera"}).json()
            params = {"connection_id": vision["connection_id"]}
            self.assertEqual(seller.post(path + "/analyze", params=params, json=photo).status_code, 409)
            verified = seller.post(session + "/vision", params={**params, "role": "vision"}).json()
            self.assertEqual(verified["image_support"], "supported")
            self.assertEqual(seller.get(session).json(), primary)
            self.assertEqual(seller.post(path + "/analyze", params={"connection_id": primary["connection_id"]},
                                         json=photo).status_code, 409)
            result = seller.post(path + "/analyze", params=params, json=photo)
            self.assertEqual(result.json()["title"], "LG")
            self.assertEqual(model.call_args.args[0].model, "camera")
            self.assertTrue(model.call_args.kwargs["photo"].startswith("/9j/"))
            self.assertEqual(model.await_count, 4)
            events = seller.get("/api/admin/scraping/agent-events").json()["events"]
            event = next(e for e in events if e["agent_name"] == "VisionAgent" and e["status"] == "completed")
            self.assertEqual(event["validation"]["model_calls"], 1)
            self.assertNotIn(photo["photo"], json.dumps(events))
            self.assertNotIn("OLED55C4", json.dumps(events))
            seller.delete(session + "?role=vision")
            self.assertEqual(seller.get(session).json(), primary)
        self.assertEqual(guest.get(path).json()["items"], [])
        identifier = seller.post(path, json=publish).json()["id"]
        item = guest.get(path).json()["items"][0]
        self.assertEqual(item["title"], offer["title"])
        self.assertNotIn("owner", item)
        self.assertFalse(item["mine"])
        self.assertEqual(guest.get(path + "/" + identifier + "/photo").headers["content-type"], "image/jpeg")
        self.assertEqual(self.customer.delete(path + "/" + identifier).status_code, 404)
        library = path + "/library"
        action = path + "/" + identifier + "/library/"
        self.assertEqual(guest.put(action + "view").status_code, 204)
        self.assertEqual(guest.get(library).json()["recent"][0]["id"], identifier)
        self.assertEqual(self.customer.get(library).json(), {"recent": [], "saved": []})
        self.assertEqual(self.customer.put(action + "save").status_code, 204)
        self.assertEqual(self.customer.put(action + "save").status_code, 204)
        self.assertEqual(self.customer.get(library).json()["saved"], [item])
        self.assertFalse(guest.get(library).json()["saved"])
        self.assertFalse(seller.get(library).json()["saved"])
        self.customer.put(action + "view")
        self.customer.put(action + "remove")
        self.assertFalse(self.customer.get(library).json()["saved"])
        self.assertEqual(self.customer.get(library).json()["recent"][0]["id"], identifier)
        self.customer.put(action + "save")
        own = self.customer.post(path, json=publish).json()["id"]
        self.assertEqual([p["id"] for p in self.customer.get(path + "?mine=true").json()["items"]], [own])
        self.assertTrue(self.customer.get(path + "?listing=" + own).json()["items"][0]["mine"])
        self.assertFalse(seller.get(path + "?listing=" + own).json()["items"][0]["mine"])
        for change in ({"price": 60000}, {"category": "laptop"}):
            seller.post(path, json={**photo, "offer": {**offer, **change}})
        with patch.object(ModelGateway, "complete", new_callable=AsyncMock, return_value="OK"):
            self.customer.post("/api/agent-model/session", json=conn)
        state = self.customer.post("/api/research", json={"request": "TV under 50,000 TL"}).json()
        shared = "/api/research/" + state["id"]
        self.assertEqual(self.customer.post(shared + "/discover").status_code, 409)
        self.assertEqual(self.customer.put(shared + "/result-source/used").status_code, 409)
        self.customer.put(shared + "/brief", json={"category": "television", "budget_try": 50000})
        with patch.object(ModelGateway, "complete", new_callable=AsyncMock, return_value='{"mappings":[]}'):
            for _ in range(2):
                self.customer.post(shared + "/discover")
                products = self._poll_discovery(state["id"])["research"]["candidates"]
                self.assertEqual([p["listing_id"] for p in products if p["listing_id"]], [identifier])
                self.assertTrue(any(p["model_code"] == "OLED55C4" and not p["listing_id"] for p in products))
        used = next(p for p in products if p["listing_id"])
        self.assertEqual(used["attributes"][0]["verification"], "unverified")
        self.assertEqual(used["status"], "active")
        updated = self.customer.put(shared + "/brief", json={
            "category": "television", "budget_try": 50000, "min_screen_inches": 50,
        }).json()
        self.assertEqual(next(c["status"] for c in updated["candidates"] if c["listing_id"]), "pending")
        with patch.object(ModelGateway, "complete", new_callable=AsyncMock,
                          return_value='{"intent":"advice","response":"Compare prices."}') as model:
            reply = self.customer.post("/api/agent-model/research/" + state["id"] + "/needs-reply",
                                       json={"turn_count": 0, "answer": "Which used TV?"})
            self.assertEqual(reply.status_code, 200, reply.text[:250])
            context = json.loads(model.call_args.args[2])["products"]
            self.assertEqual({p["second_hand"] for p in context}, {True, False})
            for i, message in enumerate(["ikinci el de bakalım", "bir şeyi değiştirmek istemiyorum"], start=1):
                saved = self.customer.post("/api/agent-model/research/" + state["id"] + "/needs-reply",
                                           json={"turn_count": i, "answer": message}).json()
                self.assertIsNone(saved["follow_up"])
                self.assertEqual(saved["brief"], updated["brief"])
                if i == 1:
                    self.assertIn("1 ikinci el", saved["needs_turns"][-1]["response"])
            self.assertEqual(model.await_count, 1)
        another = seller.post(path, json=publish).json()["id"]
        for source in ("used", "other", "all", "used"):
            refreshed = self.customer.put(shared + "/result-source/" + source).json()
            self.assertEqual(refreshed["result_source"], source)
            self.assertEqual(len(refreshed["needs_turns"]), 3)
            self.assertCountEqual([c["listing_id"] for c in refreshed["candidates"] if c["listing_id"]],
                                  [identifier, another])
        self.assertEqual(self.customer.get(shared).json()["result_source"], "used")
        self.assertEqual(seller.delete(path + "/" + identifier).status_code, 204)
        self.assertEqual(self.customer.get(library).json(), {"recent": [], "saved": []})
        self.assertEqual(guest.get(library).json()["recent"], [])
        self.assertEqual(self.customer.put(action + "save").status_code, 404)
        saved = self.customer.get(shared).json()["candidates"]
        self.assertEqual(next(p["status"] for p in saved if p["listing_id"] == identifier), "eliminated")

    def test_model_research_flows_from_needs_to_sourced_decision_and_chat(self) -> None:
        calls = []

        async def model_reply(_connection, system, prompt, **_limits):
            if system.startswith("Reply with the word OK"):
                return "OK"
            if system.startswith("Turn the user's buying request"):
                calls.append("needs")
                self.assertIn("50,000 TL", prompt)
                return json.dumps({"brief": {
                    "category": "television", "budget_try": 50_000, "min_screen_inches": 55,
                    "preferences": ["Ekran titriyor"],
                }})
            if system.startswith("Select review excerpts"):
                calls.append("experience")
                reviews = json.loads(prompt)["reviews"]
                quote = "OLED55C4 ekran titriyor."
                return json.dumps({"selections": [
                    {"number": int(number), "quote": quote} for number, text in reviews.items() if quote in text
                ]})
            if system.startswith("Explain DeciMate"):
                calls.append("explanation")
                self.assertIn("akakce.com/yorum", prompt)
                return "Check the cited screen-flicker complaint before choosing."
            if system.startswith("Act as DeciMate"):
                calls.append("chat")
                context = json.loads(prompt)
                self.assertTrue(any(product["model_code"] == "OLED55C4" for product in context["products"]))
                self.assertEqual(context["decision_support"]["next_step"], decision_step)
                return '{"intent":"advice","response":"Compare the shortlisted TVs before choosing."}'
            return '{"mappings":[]}'

        with patch.object(ModelGateway, "complete", new_callable=AsyncMock, side_effect=model_reply):
            connected = self.customer.post("/api/agent-model/session", json={
                "mode": "local", "base_url": "http://127.0.0.1:8001/v1", "model": "pipeline-test",
            })
            self.assertEqual(connected.status_code, 200, connected.text)
            draft = self.customer.post("/api/agent-model/research", json={
                "request": "I want a 55-inch TV under 50,000 TL. I want to check if the screen flickers.",
            })
            self.assertEqual(draft.status_code, 201, draft.text)
            research = draft.json()
            research_id = research["id"]
            shared = f"/api/research/{research_id}"
            model = f"/api/agent-model/research/{research_id}"
            self.assertEqual(self.customer.post(shared + "/discover").status_code, 409)
            self.assertEqual(self.customer.put(shared + "/brief", json=research["brief"]).status_code, 200)
            started = self.customer.post(shared + "/discover")
            self.assertEqual(started.status_code, 202, started.text)
            discovered = self._poll_discovery(research_id)["research"]
            self.assertEqual(discovered["discovery_status"], "completed", discovered["discovery_error"])
            lg = next(item for item in discovered["candidates"] if item["model_code"] == "OLED55C4")
            for field, value in (("price_try", 44_999), ("screen_inches", 55)):
                self.assertTrue(any(e["field"] == field and e["value"] == value and e["mode"] == "live"
                                    and e["source_url"] for e in lg["evidence"]), (field, lg["evidence"]))
            self.assertEqual(lg["status"], "active")
            self.assertTrue(any(c["status"] == "eliminated" for c in discovered["candidates"]))

            analysis = self.customer.post(model + "/analysis", json={"explain": True})
            self.assertEqual(analysis.status_code, 200, analysis.text)
            report = analysis.json()["report"]
            self.assertIn(lg["id"], report["advice"]["eligible_candidate_ids"])
            decision_step = report["advice"]["next_step"]
            finding = next(item for item in report["advice"]["preference_findings"] if item["candidate_id"] == lg["id"])
            self.assertEqual(finding["summary"], "OLED55C4 ekran titriyor.")
            self.assertTrue(finding["passage_id"])
            self.assertEqual(finding["source_url"], "https://www.akakce.com/yorum/lg-oled55c4-review-1.html")
            self.assertEqual(analysis.json()["explanation"], "Check the cited screen-flicker complaint before choosing.")
            self.assertIsNone(analysis.json()["research"]["selection"])
            reply = self.customer.post(model + "/needs-reply", json={"turn_count": 0, "answer": "Which should I compare?"})
            self.assertEqual(reply.status_code, 200, reply.text)
            self.assertIn("Compare the shortlisted TVs", reply.json()["needs_turns"][-1]["response"])
            self.assertEqual(reply.json()["brief"], research["brief"])
        self.assertEqual(calls, ["needs", "experience", "explanation", "chat"])

    def test_e2e_automated_discovery_pending_comparison_and_admin_console(self) -> None:
        # 1. Verify non-admin cannot access scraping admin endpoints
        self.assertEqual(self.customer.get("/api/admin/scraping/sources").status_code, 403)
        self.assertEqual(self.customer.get("/api/admin/scraping/executions").status_code, 403)
        self.assertEqual(self.customer.get("/api/admin/scraping/agent-events").status_code, 403)

        # 2. Seeded sources initially start untested; SSRF rejected on custom URL
        sources_resp = self.admin.get("/api/admin/scraping/sources")
        self.assertEqual(sources_resp.status_code, 200)
        sources = {s["key"]: s for s in sources_resp.json()["sources"]}
        self.assertEqual(sources["akakce"]["availability"], "untested")
        self.assertEqual(sources["fiyatgetir"]["availability"], "untested")
        self.assertNotIn("cimri", sources)
        self.assertNotIn("sephora_tr", sources)
        self.assertEqual(sources["amazon_tr"]["availability"], "untested")

        for bad_url in ("http://127.0.0.1:8080", "http://169.254.169.254/latest"):
            bad_resp = self.admin.post(
                "/api/admin/scraping/sources",
                json={"name": "BadLocal", "base_url": bad_url, "adapter": "generic"},
            )
            self.assertEqual(bad_resp.status_code, 422)

        # 3. Admin adds a custom public source, edits it, tests it, and tests restricted & credentialed sources
        custom = self.admin.post(
            "/api/admin/scraping/sources",
            json={"name": "ExampleShop", "base_url": "https://shop.example.test", "adapter": "generic", "categories": ["television"]},
        )
        self.assertEqual(custom.status_code, 201)
        custom_id = custom.json()["id"]
        self.assertEqual(
            self.admin.patch(f"/api/admin/scraping/sources/{custom_id}", json={"notes": "Structured JSON-LD store"}).status_code,
            200,
        )
        test_ok = self.admin.post(f"/api/admin/scraping/sources/{custom_id}/test", json={"category": "television"})
        self.assertEqual(test_ok.status_code, 200)
        self.assertEqual(test_ok.json()["source"]["availability"], "operational")

        # Amazon public HTML check via Admin Test when Creators API credentials are absent
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("DECIMATE_AMAZON_CREATORS_CREDENTIAL_ID", None)
            amz_test = self.admin.post(f"/api/admin/scraping/sources/{sources['amazon_tr']['id']}/test", json={"category": "television"})
        self.assertEqual(amz_test.status_code, 200)
        self.assertEqual(amz_test.json()["source"]["availability"], "operational")
        self.assertEqual(amz_test.json()["report"]["mode"], "public_html")

        # Amazon HTML bot check & HTTP 503 temporary unavailability
        amz_html = self.admin.post(
            "/api/admin/scraping/sources",
            json={"name": "AmazonHTMLCheck", "base_url": "https://amazoncheck.example.test", "adapter": "generic", "categories": ["television"]},
        )
        amz_html_test = self.admin.post(f"/api/admin/scraping/sources/{amz_html.json()['id']}/test", json={"category": "television"})
        self.assertEqual(amz_html_test.status_code, 200)
        self.assertEqual(amz_html_test.json()["source"]["availability"], "restricted")
        self.assertFalse(amz_html_test.json()["report"]["ok"])
        self.admin.patch(f"/api/admin/scraping/sources/{amz_html.json()['id']}", json={"enabled": False})

        temp_busy = self.admin.post(
            "/api/admin/scraping/sources",
            json={"name": "TempBusyStore", "base_url": "https://tempbusy.example.test", "adapter": "generic", "categories": ["television"]},
        )
        temp_test = self.admin.post(f"/api/admin/scraping/sources/{temp_busy.json()['id']}/test", json={"category": "television"})
        self.assertEqual(temp_test.status_code, 200)
        self.assertEqual(temp_test.json()["source"]["availability"], "temporarily_unavailable")
        self.assertFalse(temp_test.json()["report"]["ok"])
        self.admin.patch(f"/api/admin/scraping/sources/{temp_busy.json()['id']}", json={"enabled": False})

        # Restricted 403 source test
        restricted = self.admin.post(
            "/api/admin/scraping/sources",
            json={"name": "BlockedSite", "base_url": "https://restricted.example.test", "adapter": "generic", "categories": ["television"]},
        )
        restricted_id = restricted.json()["id"]
        rtest = self.admin.post(f"/api/admin/scraping/sources/{restricted_id}/test", json={"category": "television"})
        self.assertEqual(rtest.status_code, 200)
        self.assertEqual(rtest.json()["source"]["availability"], "restricted")
        # Disable BlockedSite so discovery logs it cleanly as skipped without delaying
        self.admin.patch(f"/api/admin/scraping/sources/{restricted_id}", json={"enabled": False})

        # 4. Customer creates research session with a distinctive private phrase
        private_phrase = "PRIVATE_USER_PHRASE_DO_NOT_LEAK_7741"
        created = self.customer.post(
            "/api/research",
            json={"request": f"Looking for a 55 inch 4K TV under 50000 TL for {private_phrase}"},
        )
        self.assertEqual(created.status_code, 201)
        rid = created.json()["id"]
        brief = created.json()["brief"]

        # Confirm brief with mandatory 120 Hz refresh_rate and OLED preference
        brief["category"] = "television"
        brief["budget_try"] = 50000
        brief["min_screen_inches"] = 55.0
        brief["preferences"] = ["OLED"]
        brief["requirements"] = [
            {"name": "Refresh rate", "value": "120 Hz", "required": True, "comparison": "match"},
        ]
        confirmed = self.customer.put(f"/api/research/{rid}/brief", json=brief)
        self.assertEqual(confirmed.status_code, 200)
        self.assertTrue(confirmed.json()["confirmed"])

        # 5. Automated discovery without any manual product URLs
        disc = self.customer.post(f"/api/research/{rid}/discover")
        self.assertEqual(disc.status_code, 202)
        done = self._poll_discovery(rid)
        self.assertEqual(done["research"]["discovery_turn_count"], len(done["research"]["needs_turns"]))
        steps = done["job"]["steps"]
        self.assertEqual(steps[0]["name"], "ResearchPlanner")
        self.assertEqual(steps[-1]["name"], "DecisionEngine")
        self.assertTrue(all(set(step) == {"name", "status"} for step in steps))
        research = done["research"]
        self.assertEqual(research["discovery_status"], "completed")

        # User-facing payload must never expose internal prompts or private agent trace tables
        user_dump = json.dumps(research)
        self.assertNotIn("DecisionEngine", user_dump)
        self.assertNotIn("SourceScrapingRunner", user_dump)

        by_name = {c["name"]: c for c in research["candidates"]}
        # LG OLED55C4 (44999 TRY, 55 in, 120 Hz, OLED) -> active
        lg = next(c for n, c in by_name.items() if "OLED55C4" in n)
        self.assertEqual(lg["status"], "active")
        passages = self.customer.get(f"/api/research/{rid}/passages", params={"model_code": lg["model_code"]}).json()
        reviews = [p for p in passages if p["kind"] == "review"]
        self.assertEqual([(p["source_url"], p["mode"], p["text"]) for p in reviews],
                         [("https://www.akakce.com/yorum/lg-oled55c4-review-1.html", "live", "OLED55C4 ekran titriyor.")])
        self.assertFalse(any(a["key"] == "price_try" for a in lg["attributes"]))  # multi-offer didn't trigger conflict

        # Samsung QE55S90D (42500 TRY, 55 in, missing refresh_rate) -> pending
        samsung = next(c for n, c in by_name.items() if "QE55S90D" in n)
        self.assertEqual(samsung["status"], "pending")

        # TCL 65C855 (75000 TRY > 50000 TL) -> eliminated
        tcl = next(c for n, c in by_name.items() if "65C855" in n)
        self.assertEqual(tcl["status"], "eliminated")

        # 6. Resolve Pending Samsung by supplying verified evidence via user inspection endpoint
        ev_resp = self.customer.post(
            f"/api/research/{rid}/candidates/{samsung['id']}/evidence",
            json={
                "field": "attribute",
                "attribute_name": "Refresh rate",
                "value": "120 Hz",
                "source_url": "https://www.akakce.com/televizyon/en-ucuz-samsung-qe55s90d-55-140-ekran-4k-smart-tv-fiyati,222.html",
                "source_checked": True,
            },
        )
        self.assertEqual(ev_resp.status_code, 200)
        samsung_after = next(c for c in ev_resp.json()["candidates"] if c["id"] == samsung["id"])
        self.assertEqual(samsung_after["status"], "active")

        # Recheck endpoint also succeeds
        recheck_resp = self.customer.post(f"/api/research/{rid}/candidates/{lg['id']}/recheck")
        self.assertEqual(recheck_resp.status_code, 200)

        # 7. Shortlist both viable TVs and check Feature Comparison table + dynamic budget update
        self.customer.post(f"/api/research/{rid}/candidates/{lg['id']}/decision", json={"action": "shortlist"})
        self.customer.post(f"/api/research/{rid}/candidates/{samsung['id']}/decision", json={"action": "shortlist"})
        cmp1 = self.customer.get(f"/api/research/{rid}/comparison").json()
        self.assertEqual(len(cmp1["candidates"]), 2)
        row_keys = {r["key"]: r for r in cmp1["rows"]}
        self.assertIn("price_try", row_keys)
        self.assertIn("refresh_rate", row_keys)
        self.assertTrue(row_keys["price_try"]["has_difference"])

        # Tighten budget to 43000 -> LG (44999 TRY) becomes eliminated & drops off active shortlist comparison
        brief["budget_try"] = 43000
        self.customer.put(f"/api/research/{rid}/brief", json=brief)
        cmp2 = self.customer.get(f"/api/research/{rid}/comparison").json()
        self.assertEqual([c["id"] for c in cmp2["candidates"]], [samsung["id"]])

        # 8. Admin inspects executions, single run detail, and structured agent events (and private chat is NOT leaked)
        execs = self.admin.get(f"/api/admin/scraping/executions?research_id={rid}").json()
        self.assertGreaterEqual(len(execs["jobs"]), 1)
        self.assertGreaterEqual(len(execs["runs"]), 1)
        run_id = execs["runs"][0]["id"]
        run_detail = self.admin.get(f"/api/admin/scraping/executions/{run_id}")
        self.assertEqual(run_detail.status_code, 200)

        events_resp = self.admin.get(f"/api/admin/scraping/agent-events?research_id={rid}").json()
        events = events_resp["events"]
        steps = {e["step"] for e in events}
        self.assertIn("research_planner", steps)
        self.assertIn("source_scraping:akakce", steps)
        self.assertIn("ai_extraction_classifier", steps)
        self.assertIn("product_matching_and_evaluation", steps)

        admin_dump = json.dumps({"execs": execs, "events": events})
        self.assertNotIn(private_phrase, admin_dump)


if __name__ == "__main__":
    unittest.main()
