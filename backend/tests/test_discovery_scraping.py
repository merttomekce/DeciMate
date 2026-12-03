"""Offline tests for robots.txt policy, polite HTTP client, website adapters, research planner,
AI-assisted classification, cross-source deduplication & conflicts, automated E2E discovery,
and Admin Website Source Management.
"""

from __future__ import annotations

import asyncio
import json

import httpx
from fastapi.testclient import TestClient

from decimate_api.config import Settings
from decimate_api.db.models import Source, SourceRun, make_engine, make_session_factory
from decimate_api.discovery.adapters import get_adapter
from decimate_api.discovery.http import AccessBlocked, BudgetExhausted, FetchFailed, HostLimiter, PoliteHttpClient, RequestBudget, RobotsBlocked
from decimate_api.discovery.models import RawListing, RawOffer, RawSpec
from decimate_api.discovery.normalize import classify_with_ai, merge_products, normalize_listing
from decimate_api.discovery.planner import plan_research
from decimate_api.discovery.registry import ensure_default_sources
from decimate_api.discovery.robots import RobotsPolicy
from decimate_api.llm.sessions import SessionStore
from decimate_api.main import create_app
from decimate_api.services.runs import AppServices
from tests.conftest import Clock


# --------------------------------------------------------------------------- realistic HTML/JSON fixtures

AKAKCE_ROBOTS = """User-agent: *
Disallow: /click/
Disallow: /*?s=*
Disallow: /*?c=*
Disallow: /*?f=*
Disallow: /*?p1=*
Disallow: /*?p2=*
Disallow: /*?sayfa=*
Allow: /
"""

CIMRI_ROBOTS = """User-agent: *
Disallow: /arama
Disallow: /arama?q=*
Disallow: /api/
Disallow: /offer/*
Disallow: /*?marka=*
Disallow: *filtre=*
Allow: /
"""

AKAKCE_LISTING_HTML = """<!doctype html><html><head>
<script type="application/ld+json">
{
  "@context": "https://schema.org",
  "@graph": [{
    "@type": "ItemList",
    "itemListElement": [
      {
        "@type": "ListItem",
        "position": 1,
        "item": {
          "@type": "Product",
          "name": "iFFALCON 65U95A 65 inç 4K Mini LED TV",
          "url": "https://www.akakce.com/televizyon/en-ucuz-iffalcon-65u95a.html",
          "image": "https://cdn.akakce.com/img/iffalcon65.jpg",
          "brand": {"@type": "Brand", "name": "iFFALCON"},
          "offers": {"@type": "AggregateOffer", "lowPrice": 28499, "priceCurrency": "TRY"},
          "additionalProperty": [
            {"@type": "PropertyValue", "name": "Ekran Boyutu", "value": "65 inç"},
            {"@type": "PropertyValue", "name": "Görüntü Teknolojisi", "value": "Mini LED"}
          ]
        }
      },
      {
        "@type": "ListItem",
        "position": 2,
        "item": {
          "@type": "Product",
          "name": "SmallView 43F20 43 inç Smart TV",
          "url": "https://www.akakce.com/televizyon/en-ucuz-smallview-43f20.html",
          "image": "https://cdn.akakce.com/img/small43.jpg",
          "brand": {"@type": "Brand", "name": "SmallView"},
          "offers": {"@type": "Offer", "price": 12999, "priceCurrency": "TRY"},
          "additionalProperty": [
            {"@type": "PropertyValue", "name": "Ekran Boyutu", "value": "43 inç"}
          ]
        }
      },
      {
        "@type": "ListItem",
        "position": 3,
        "item": {
          "@type": "Product",
          "name": "MysteryTech 58Q70 58 inç QLED TV",
          "url": "https://www.akakce.com/televizyon/en-ucuz-mystery-58q70.html",
          "image": "https://cdn.akakce.com/img/mystery58.jpg",
          "brand": {"@type": "Brand", "name": "MysteryTech"},
          "offers": {"@type": "Offer", "price": 25999, "priceCurrency": "TRY"},
          "additionalProperty": [
            {"@type": "PropertyValue", "name": "Ekran Boyutu", "value": "58 inç"}
          ]
        }
      }
    ]
  }]
}
</script>
</head><body><h1>Televizyonlar</h1></body></html>"""

AKAKCE_DETAIL_IFFALCON = """<!doctype html><html><head>
<script type="application/ld+json">
{
  "@context": "https://schema.org",
  "@type": "Product",
  "name": "iFFALCON 65U95A 65 inç 4K Mini LED TV",
  "sku": "65U95A",
  "gtin13": "6901234567890",
  "brand": {"@type": "Brand", "name": "iFFALCON"},
  "image": "https://cdn.akakce.com/img/iffalcon65.jpg",
  "offers": {
    "@type": "AggregateOffer",
    "offers": [
      {
        "@type": "Offer",
        "price": 28499,
        "priceCurrency": "TRY",
        "url": "https://www.trendyol.com/iffalcon-65u95a-p-123",
        "seller": {"@type": "Organization", "name": "Trendyol/MediaMarkt"},
        "availability": "https://schema.org/InStock"
      },
      {
        "@type": "Offer",
        "price": 29200,
        "priceCurrency": "TRY",
        "url": "https://www.hepsiburada.com/iffalcon-65u95a",
        "seller": {"@type": "Organization", "name": "Hepsiburada"},
        "availability": "https://schema.org/InStock"
      }
    ]
  }
}
</script>
</head><body>
<script>
window.__META__ = {&quot;descriptiveText&quot;:[0,&quot;Ekran Boyutu: 65 inç / 165 cm, Çözünürlük Formatı: 4K, Görüntü Teknolojisi: Mini LED, İşletim Sistemi: Google TV, Yenileme Hızı: 144 Hz, HDMI 2.1: Yes, Dolby Vision, VRR, HDR10+&quot;]};
</script>
</body></html>"""

AKAKCE_DETAIL_SMALL = """<!doctype html><html><head>
<script type="application/ld+json">
{
  "@context": "https://schema.org",
  "@type": "Product",
  "name": "SmallView 43F20 43 inç Smart TV",
  "sku": "43F20",
  "brand": {"@type": "Brand", "name": "SmallView"},
  "offers": {"@type": "Offer", "price": 12999, "priceCurrency": "TRY", "url": "https://www.vatanbilgisayar.com/43f20", "seller": {"@type": "Organization", "name": "Vatan"}}
}
</script></head><body>
<script>
window.__META__ = {"descriptiveText":[0,"Ekran Boyutu: 43 inç, Yenileme Hızı: 60 Hz"]};
</script>
</body></html>"""

# Intentionally lacks HDMI 2.1 / refresh rate so it stays Pending when HDMI 2.1 is hard or unchecked
AKAKCE_DETAIL_MYSTERY = """<!doctype html><html><head>
<script type="application/ld+json">
{
  "@context": "https://schema.org",
  "@type": "Product",
  "name": "MysteryTech 58Q70 58 inç QLED TV",
  "sku": "58Q70",
  "brand": {"@type": "Brand", "name": "MysteryTech"},
  "offers": {"@type": "Offer", "price": 25999, "priceCurrency": "TRY", "url": "https://www.n11.com/mystery58", "seller": {"@type": "Organization", "name": "N11/Electro"}}
}
</script></head><body>
<script>
window.__META__ = {"descriptiveText":[0,"Ekran Boyutu: 58 inç, Görüntü Teknolojisi: QLED"]};
</script>
</body></html>"""

CIMRI_CHALLENGE_HTML = "<html><head><title>Güvenlik doğrulaması | Cimri</title></head><body>Doğrulama</body></html>"


def _noop_sleep(_secs: float):
    return None


def _make_settings(tmp_path, **overrides) -> Settings:
    defaults: dict = {
        "database_url": f"sqlite:///{tmp_path / 'disc.db'}",
        "qdrant_url": None,
        "qdrant_path": None,
        "rag_enabled": False,
        "discovery_enabled": True,
        "allow_private_fetch_urls": True,
        "admin_token": "adm-test-token",
        "admin_username": "admin",
        "admin_password": "adm-password-123",
        "_env_file": None,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _mock_transport(routes: dict[str, tuple[int, dict[str, str], str]]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if u in routes:
            st, hdrs, body = routes[u]
            return httpx.Response(st, headers=hdrs, text=body, request=request)
        # Fallback for /robots.txt
        if request.url.path == "/robots.txt":
            return httpx.Response(404, text="", request=request)
        return httpx.Response(404, text="not found", request=request)

    return httpx.MockTransport(handler)


# --------------------------------------------------------------------------- 1. Robots & PoliteHttpClient tests


def test_robots_policy_wildcards_and_real_site_rules() -> None:
    akakce = RobotsPolicy(AKAKCE_ROBOTS, "DeciMateBot")
    assert akakce.check("https://www.akakce.com/televizyon.html").allowed
    assert akakce.check("https://www.akakce.com/arama/?q=televizyon").allowed
    assert not akakce.check("https://www.akakce.com/televizyon.html?p1=20000").allowed
    assert not akakce.check("https://www.akakce.com/click/12345").allowed

    cimri = RobotsPolicy(CIMRI_ROBOTS, "DeciMateBot")
    assert cimri.check("https://www.cimri.com/televizyon").allowed
    assert not cimri.check("https://www.cimri.com/arama?q=tv").allowed
    assert not cimri.check("https://www.cimri.com/televizyon?marka=samsung").allowed

    # Longer specific Allow overrides shorter Disallow
    p = RobotsPolicy("User-agent: *\nDisallow: /shop\nAllow: /shop/public.html$\nCrawl-delay: 4", "DeciMateBot")
    assert not p.check("https://example.com/shop/private").allowed
    d = p.check("https://example.com/shop/public.html")
    assert d.allowed and d.crawl_delay == 4.0


def test_polite_http_client_blocks_disallowed_and_reports_challenges(tmp_path) -> None:
    cfg = _make_settings(tmp_path)
    transport = _mock_transport(
        {
            "https://www.cimri.com/robots.txt": (200, {}, CIMRI_ROBOTS),
            "https://www.cimri.com/televizyon": (403, {"content-type": "text/html"}, CIMRI_CHALLENGE_HTML),
            "https://www.akakce.com/robots.txt": (200, {}, AKAKCE_ROBOTS),
            "https://www.akakce.com/televizyon.html": (200, {"content-type": "text/html"}, AKAKCE_LISTING_HTML),
        }
    )
    client = PoliteHttpClient(cfg, limiter=HostLimiter(), transport=transport, sleep=_noop_sleep)

    # Disallowed by robots.txt
    try:
        asyncio.run(client.get("https://www.cimri.com/arama?q=tv", allowed_hosts={"www.cimri.com"}))
        raise AssertionError("Expected RobotsBlocked")
    except RobotsBlocked:
        pass

    # Challenge / 403 raises AccessBlocked immediately without bypassing
    try:
        asyncio.run(client.get("https://www.cimri.com/televizyon", allowed_hosts={"www.cimri.com"}))
        raise AssertionError("Expected AccessBlocked")
    except AccessBlocked as exc:
        assert exc.status == 403

    # Unregistered host refused
    try:
        asyncio.run(client.get("https://evil.example.com/p", allowed_hosts={"www.akakce.com"}))
        raise AssertionError("Expected FetchFailed")
    except FetchFailed:
        pass

    # Budget enforced
    budget = RequestBudget(1)
    res = asyncio.run(client.get("https://www.akakce.com/televizyon.html", allowed_hosts={"www.akakce.com"}, budget=budget))
    assert res.status == 200
    try:
        asyncio.run(
            client.get(
                "https://www.akakce.com/televizyon.html",
                allowed_hosts={"www.akakce.com"},
                budget=budget,
                use_cache=False,
            )
        )
        raise AssertionError("Expected BudgetExhausted")
    except BudgetExhausted:
        pass


# --------------------------------------------------------------------------- 2. Adapters tests


def test_akakce_cimri_amazon_and_generic_adapters(tmp_path) -> None:
    cfg = _make_settings(tmp_path)
    clock = Clock()
    api_calls: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if u == "https://www.akakce.com/robots.txt":
            return httpx.Response(200, text=AKAKCE_ROBOTS, request=request)
        if u == "https://www.akakce.com/televizyon.html":
            return httpx.Response(200, text=AKAKCE_LISTING_HTML, request=request)
        if u == "https://www.akakce.com/televizyon/en-ucuz-iffalcon-65u95a.html":
            return httpx.Response(200, text=AKAKCE_DETAIL_IFFALCON, request=request)
        if u == "https://www.akakce.com/televizyon/en-ucuz-smallview-43f20.html":
            return httpx.Response(200, text=AKAKCE_DETAIL_SMALL, request=request)
        if u == "https://www.akakce.com/televizyon/en-ucuz-mystery-58q70.html":
            return httpx.Response(200, text=AKAKCE_DETAIL_MYSTERY, request=request)
        if u == "https://www.cimri.com/robots.txt":
            return httpx.Response(200, text=CIMRI_ROBOTS, request=request)
        if u == "https://www.cimri.com/televizyon":
            return httpx.Response(403, text=CIMRI_CHALLENGE_HTML, request=request)
        if u == "https://api.amazon.co.uk/auth/o2/token":
            return httpx.Response(200, json={"access_token": "tok-123", "expires_in": 3600}, request=request)
        if u == "https://creatorsapi.amazon/catalog/v1/searchItems":
            api_calls.append(json.loads(request.content.decode()))
            return httpx.Response(
                200,
                json={
                    "searchResult": {
                        "items": [
                            {
                                "asin": "B0TEST65U95A",
                                "detailPageURL": "https://www.amazon.com.tr/dp/B0TEST65U95A",
                                "images": {"primary": {"large": {"url": "https://m.media-amazon.com/images/65u95a.jpg"}}},
                                "itemInfo": {
                                    "title": {"displayValue": "iFFALCON 65U95A 65 inç 4K Mini LED Google TV"},
                                    "byLineInfo": {"brand": {"displayValue": "iFFALCON"}},
                                    "manufactureInfo": {"model": {"displayValue": "65U95A"}},
                                    "technicalInfo": {"refreshRate": {"displayValue": 144, "unit": "Hz"}},
                                    "features": {"displayValues": ["HDMI 2.1: Yes", "Dolby Vision"]},
                                },
                                "offersV2": {
                                    "listings": [
                                        {
                                            "price": {"money": {"amount": 29499, "currency": "TRY"}},
                                            "merchantInfo": {"name": "Amazon.com.tr"},
                                            "availability": {"type": "NOW"},
                                        }
                                    ]
                                },
                            }
                        ]
                    }
                },
                request=request,
            )
        if u == "https://shop.example.org/robots.txt":
            return httpx.Response(404, text="", request=request)
        if u == "https://shop.example.org/tvs":
            ld = {
                "@context": "https://schema.org",
                "@type": "ItemList",
                "itemListElement": [
                    {
                        "@type": "Product",
                        "name": "ExampleShop 55Q80 4K TV",
                        "url": "https://shop.example.org/p/55q80",
                        "image": "https://shop.example.org/img/55q80.png",
                        "offers": {"@type": "Offer", "price": 24999, "priceCurrency": "TRY"},
                        "additionalProperty": [{"@type": "PropertyValue", "name": "Screen size", "value": "55\""}],
                    }
                ],
            }
            return httpx.Response(200, text=f"<html><script type='application/ld+json'>{json.dumps(ld)}</script></html>", request=request)
        return httpx.Response(404, text="", request=request)

    transport = httpx.MockTransport(handler)
    client = PoliteHttpClient(cfg, limiter=HostLimiter(), transport=transport, sleep=_noop_sleep, clock=clock)

    # AkakceAdapter extracts category ItemList + detail AggregateOffer + descriptiveText specs
    ak_src = Source(key="akakce", name="Akakçe", base_url="https://www.akakce.com", adapter="akakce", enabled=True, categories=["tv"], config={"detail_limit": 3})
    ak = get_adapter("akakce")
    assert ak is not None
    step = ak.plan_step(ak_src, "tv", ["televizyon"], [], 3)
    assert step is not None and step.paths == ["/televizyon.html"]
    listings, _ = asyncio.run(ak.discover(client, cfg, ak_src, step, RequestBudget(6)))
    assert len(listings) == 3
    iff = next(l for l in listings if "65U95A" in l.name)
    assert iff.image_url == "https://cdn.akakce.com/img/iffalcon65.jpg"
    assert len(iff.offers) == 2 and iff.offers[0].seller == "Trendyol/MediaMarkt"
    assert any(sp.label == "Yenileme Hızı" and "144" in sp.value for sp in iff.specs)
    assert any(sp.label == "vrr" for sp in iff.specs)

    # CimriAdapter propagates AccessBlocked on 403 challenge without retrying/bypassing
    cm_src = Source(key="cimri", name="Cimri", base_url="https://www.cimri.com", adapter="cimri", enabled=True, categories=["tv"])
    cm = get_adapter("cimri")
    assert cm is not None
    cm_step = cm.plan_step(cm_src, "tv", ["televizyon"], [], 2)
    assert cm_step is not None
    try:
        asyncio.run(cm.discover(client, cfg, cm_src, cm_step, RequestBudget(3)))
        raise AssertionError("Expected AccessBlocked for Cimri 403")
    except AccessBlocked:
        pass

    # AmazonTrAdapter: missing credentials -> status check reports cleanly without calling network
    amz_src = Source(key="amazon_tr", name="Amazon Türkiye", base_url="https://www.amazon.com.tr", adapter="amazon_tr", enabled=True, categories=["tv"])
    amz = get_adapter("amazon_tr")
    assert amz is not None
    ok, _ = amz.credentials_status(cfg, amz_src)
    assert not ok

    # With credentials configured -> uses OAuth2 + Creators API
    cfg_amz = _make_settings(
        tmp_path,
        amazon_creators_credential_id="cid",
        amazon_creators_credential_secret="csec",
        amazon_partner_tag="decimate-21",
    )
    ok2, _ = amz.credentials_status(cfg_amz, amz_src)
    assert ok2
    amz_step = amz.plan_step(amz_src, "tv", ["4K Mini LED TV"], [{"attribute": "price_try", "kind": "hard", "operator": "lte", "value": 30000}], 3)
    assert amz_step is not None and amz_step.filters.get("maxPrice") == 3000000
    amz_items, _ = asyncio.run(amz.discover(client, cfg_amz, amz_src, amz_step, RequestBudget(3)))
    assert len(amz_items) == 1
    assert amz_items[0].offers[0].seller == "Amazon.com.tr"
    assert api_calls and api_calls[0]["marketplace"] == "www.amazon.com.tr"

    # GenericStructuredAdapter works for newly registered sites
    gen_src = Source(key="exampleshop", name="ExampleShop", base_url="https://shop.example.org", adapter="generic_structured", enabled=True, categories=["tv"], config={"category_paths": {"tv": "/tvs"}})
    gen = get_adapter("generic_structured")
    assert gen is not None
    gen_step = gen.plan_step(gen_src, "tv", ["tv"], [], 1)
    assert gen_step is not None
    gen_items, _ = asyncio.run(gen.discover(client, cfg, gen_src, gen_step, RequestBudget(3)))
    assert len(gen_items) == 1 and gen_items[0].name == "ExampleShop 55Q80 4K TV"


# --------------------------------------------------------------------------- 3. Planner, AI classification & deduplication


def test_planner_ai_classification_and_cross_source_dedup_conflicts(tmp_path) -> None:
    cfg = _make_settings(tmp_path)
    clock = Clock()
    engine = make_engine(cfg.database_url)
    factory = make_session_factory(engine)
    with factory() as db:
        sources = ensure_default_sources(db, clock.now)
        # Put cimri in cooldown, keep akakce active, amazon lacks creds
        for s in sources:
            if s.key == "cimri":
                s.blocked_until = clock.now.replace(year=clock.now.year + 1)
        plan = asyncio.run(
            plan_research(
                "laptop",
                ["coding", "travel"],
                [
                    {"attribute": "price_try", "kind": "hard", "operator": "lte", "value": 40000},
                    {"attribute": "ram_gb", "kind": "hard", "operator": "gte", "value": 16},
                ],
                sources,
                cfg,
                clock.now,
            )
        )
    assert plan.category == "laptop"
    assert "ram_gb" in plan.hard_attributes
    assert "weight_kg" in plan.attributes_of_interest
    assert [s.source_key for s in plan.steps] == ["akakce"]
    assert {sk.source_key for sk in plan.skipped} == {"cimri", "amazon_tr"}

    # Normalization + AI classification (hallucination guard: only maps observed labels)
    raw_a = RawListing(
        source_key="akakce",
        source_name="Akakçe",
        name="Alpha 65Q90 Smart TV",
        url="https://akakce.com/a",
        page_url="https://akakce.com/a",
        model="AQ6590",
        specs=[
            RawSpec(label="Tazeleme Degeri", value="144 Hz"),  # unfamiliar label -> needs AI
            RawSpec(label="HDMI 2.1", value="Yes"),
            RawSpec(label="Kutu Rengi", value="Siyah Kutu"),
        ],
        offers=[RawOffer(price=28500, currency="TRY", seller="Trendyol", url="https://trendyol.com/a")],
        retrieved_at=clock.now,
    )
    raw_b = RawListing(
        source_key="amazon_tr",
        source_name="Amazon Türkiye",
        name="Alpha 65Q90 65 inch TV",
        url="https://amazon.com.tr/dp/B0ALPHA",
        page_url="https://amazon.com.tr/dp/B0ALPHA",
        model="AQ6590",
        specs=[RawSpec(label="HDMI 2.1", value="No")],  # conflicts with raw_a!
        offers=[RawOffer(price=29200, currency="TRY", seller="Amazon.com.tr", url="https://amazon.com.tr/dp/B0ALPHA")],
        retrieved_at=clock.now,
    )
    raw_variant = RawListing(
        source_key="amazon_tr",
        source_name="Amazon Türkiye",
        name="Alpha 55Q90 55 inch TV",  # size guard: 55" must NOT merge with 65"
        url="https://amazon.com.tr/dp/B0ALPHA55",
        page_url="https://amazon.com.tr/dp/B0ALPHA55",
        model="AQ5590",
        specs=[RawSpec(label="Screen size", value='55"')],
        offers=[RawOffer(price=23500, currency="TRY", seller="Amazon.com.tr")],
        retrieved_at=clock.now,
    )

    class ClassifierLLM:
        async def complete_text(self, system: str, user: str, temperature: float = 0.2) -> str:
            return ""

        async def complete_json(self, system: str, user: str, schema, temperature: float = 0.0):  # noqa: ANN001
            return schema.model_validate(
                {
                    "mappings": [
                        {"raw_label": "Tazeleme Degeri", "classification": "spec", "canonical_key": "refresh_rate_hz"},
                        {"raw_label": "Kutu Rengi", "classification": "irrelevant"},
                        {"raw_label": "HallucinatedLabel", "classification": "spec", "canonical_key": "panel_type"},
                    ]
                }
            )

    prods = [normalize_listing(r, "tv") for r in (raw_a, raw_b, raw_variant)]
    used, warns = asyncio.run(classify_with_ai(ClassifierLLM(), "tv", ["refresh_rate_hz", "hdmi_2_1"], prods))
    assert used and not warns
    assert any(s.key == "refresh_rate_hz" and s.value == 144 and s.mapping == "ai" for s in prods[0].specs)
    assert "Kutu Rengi" in prods[0].irrelevant_labels
    assert not any(s.key == "panel_type" for s in prods[0].specs)  # hallucinated label ignored

    merged, dupes, conflicts = merge_products(prods, ["refresh_rate_hz", "hdmi_2_1", "price_try"])
    assert len(merged) == 2  # raw_a + raw_b merged; 55" kept separate
    assert dupes == 1 and conflicts == 1
    alpha65 = next(p for p in merged if "65" in p.name)
    assert "hdmi_2_1" in alpha65.conflicts
    assert set(alpha65.source_keys) == {"akakce", "amazon_tr"}


# --------------------------------------------------------------------------- 4. End-to-End Automated Discovery & Admin Sources API


def test_e2e_automated_discovery_without_urls_and_admin_source_management(tmp_path) -> None:
    cfg = _make_settings(tmp_path, target_candidates_min=2, target_candidates_max=6)
    clock = Clock()
    transport = _mock_transport(
        {
            "https://www.akakce.com/robots.txt": (200, {}, AKAKCE_ROBOTS),
            "https://www.akakce.com/televizyon.html": (200, {}, AKAKCE_LISTING_HTML),
            "https://www.akakce.com/televizyon/en-ucuz-iffalcon-65u95a.html": (200, {}, AKAKCE_DETAIL_IFFALCON),
            "https://www.akakce.com/televizyon/en-ucuz-smallview-43f20.html": (200, {}, AKAKCE_DETAIL_SMALL),
            "https://www.akakce.com/televizyon/en-ucuz-mystery-58q70.html": (200, {}, AKAKCE_DETAIL_MYSTERY),
            "https://www.cimri.com/robots.txt": (200, {}, CIMRI_ROBOTS),
            "https://www.cimri.com/televizyon": (403, {}, CIMRI_CHALLENGE_HTML),
            "https://shop.example.org/robots.txt": (404, {}, ""),
            "https://shop.example.org/tvs": (
                200,
                {},
                '<html><script type="application/ld+json">{"@context":"https://schema.org","@type":"ItemList","itemListElement":[{"@type":"Product","name":"ExampleShop 55Q80","url":"https://shop.example.org/p/55q80","offers":{"@type":"Offer","price":25000,"priceCurrency":"TRY"}}]}</script></html>',
            ),
        }
    )

    engine = make_engine(cfg.database_url)
    factory = make_session_factory(engine)
    with factory() as db:
        ensure_default_sources(db, clock.now)
        db.commit()

    limiter = HostLimiter()
    svc = AppServices(
        cfg,
        factory,
        SessionStore(cfg.session_ttl_minutes * 60),
        clock=clock,
        http_client_factory=lambda: PoliteHttpClient(cfg, limiter=limiter, transport=transport, sleep=_noop_sleep, clock=clock),
    )
    app = create_app(cfg, svc)

    with TestClient(app) as user_client, TestClient(app) as admin_client:
        # Regular user cannot access admin source endpoints
        assert user_client.get("/api/v1/admin/sources").status_code == 401

        # 1. Create session, chat, confirm brief (NO manual URLs entered!)
        sid = user_client.post("/api/v1/sessions", json={"title": "Automated TV Search"}).json()["id"]
        user_client.post(
            f"/api/v1/sessions/{sid}/messages",
            json={"content": "I need a TV for PS5 and movies, at least 55 inch, maximum budget 30,000 TL"},
        )
        # Add hard HDMI 2.1 requirement so MysteryTech 58Q70 (missing HDMI 2.1) becomes Pending while iFFALCON 65U95A passes
        user_client.post(
            f"/api/v1/sessions/{sid}/requirements",
            json={"attribute": "hdmi_2_1", "label": "HDMI 2.1", "kind": "hard", "operator": "is_true", "value": True},
        )
        assert user_client.post(f"/api/v1/sessions/{sid}/brief/confirm", params={"auto_research": "true"}).status_code == 200

        # Wait briefly via restore/runs or stream for auto-started run to complete
        runs = user_client.get(f"/api/v1/sessions/{sid}/research").json()
        assert len(runs) == 1
        run_id = runs[0]["id"]
        with user_client.stream("GET", f"/api/v1/sessions/{sid}/research/stream", params={"run_id": run_id}) as resp:
            for _ in resp.iter_lines():
                pass

        snap = user_client.get(f"/api/v1/sessions/{sid}/restore").json()
        assert snap["latest_run"]["status"] == "completed"
        grouped = snap["results_grouped"]
        by_name = {c["name"]: c for c in snap["candidates"]}

        # iFFALCON 65U95A passes size >= 55, price <= 30000, HDMI 2.1 == True -> viable/shortlist group
        iff = by_name["iFFALCON 65U95A 65 inç 4K Mini LED TV"]
        assert iff["state"] == "active"
        assert iff["image_url"] == "https://cdn.akakce.com/img/iffalcon65.jpg"
        assert iff["price"]["seller"] == "Trendyol/MediaMarkt"
        assert len(iff["sources"]) >= 2
        assert any(c["id"] == iff["id"] for c in grouped["shortlist"])

        # MysteryTech 58Q70 lacks HDMI 2.1 -> pending verification with explanation
        mys = by_name["MysteryTech 58Q70 58 inç QLED TV"]
        assert mys["state"] == "pending"
        assert mys["pending_details"] is not None
        assert any(c["id"] == mys["id"] for c in grouped["pending"])

        # SmallView 43F20 violates min size 55" -> eliminated
        sml = by_name["SmallView 43F20 43 inç Smart TV"]
        assert sml["state"] == "eliminated"

        # 2. Admin Panel: login, inspect default sources (Cimri is blocked honestly!), add custom source, test it, delete it
        assert admin_client.post("/api/v1/admin/auth/login", json={"token": "adm-test-token"}).status_code == 200
        src_list = admin_client.get("/api/v1/admin/sources").json()
        keys = {s["key"]: s for s in src_list["sources"]}
        assert {"akakce", "cimri", "amazon_tr"} <= set(keys)
        assert keys["akakce"]["status"] == "ok"
        assert keys["cimri"]["status"] == "blocked"
        assert keys["cimri"]["in_cooldown"] is True
        assert keys["amazon_tr"]["status"] == "credentials_missing"

        # Inspect Cimri run error log
        cimri_runs = admin_client.get(f"/api/v1/admin/sources/{keys['cimri']['id']}/runs").json()
        assert cimri_runs and cimri_runs[0]["status"] == "blocked"

        # Add a custom source via Admin API and test it
        created = admin_client.post(
            "/api/v1/admin/sources",
            json={
                "key": "exampleshop",
                "name": "Example Shop",
                "base_url": "https://shop.example.org",
                "adapter": "generic_structured",
                "enabled": False,
                "categories": ["tv"],
                "config": {"category_paths": {"tv": "/tvs"}},
                "notes": "Test custom store",
            },
        )
        assert created.status_code == 201
        ex_id = created.json()["id"]

        tested = admin_client.post(f"/api/v1/admin/sources/{ex_id}/test", json={"category": "tv"})
        assert tested.status_code == 200
        assert tested.json()["report"]["ok"] is True
        assert tested.json()["report"]["listings_found"] == 1

        # Enable it, verify overview counts, then delete custom source
        patched = admin_client.patch(f"/api/v1/admin/sources/{ex_id}", json={"enabled": True})
        assert patched.status_code == 200 and patched.json()["enabled"] is True

        ov = admin_client.get("/api/v1/admin/overview").json()
        assert ov["counts"]["sources_total"] == 4
        assert ov["counts"]["sources_blocked"] >= 1

        assert admin_client.delete(f"/api/v1/admin/sources/{ex_id}").status_code == 200
        # Default sources cannot be deleted cleanly (returns 409)
        assert admin_client.delete(f"/api/v1/admin/sources/{keys['cimri']['id']}").status_code == 409
