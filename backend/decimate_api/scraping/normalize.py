"""Deterministic normalization of raw scraped listings preserving source provenance."""

from __future__ import annotations

import re
from urllib.parse import urlparse

from .attributes import (
    attribute_display_label,
    canonical_attribute_key,
    extract_structured_text_specs,
    normalize_attribute_value,
)
from ..research_models import SourceDocument
from .models import NormalizedCandidate, NormalizedOffer, NormalizedSpec, RawProductListing, RawSpec, UnmappedSpec


def normalize_listing(raw: RawProductListing, source_id: str) -> NormalizedCandidate:
    specs: list[NormalizedSpec] = []
    unmapped: list[UnmappedSpec] = []
    seen_specs: set[tuple[str, str, str]] = set()
    structured_keys: set[str] = set()

    # Adapters extract the catalog brand separately from the specification table.
    # Retain the original page and observation time for the same evidence rules.
    specs_to_read = list(raw.specs)
    if raw.brand and raw.brand.strip():
        specs_to_read.append(RawSpec(label="Brand", value=raw.brand.strip()))
    for sp in specs_to_read:
        ckey = canonical_attribute_key(sp.label)
        if ckey and ckey != "price_try":
            display_val, scalar, unit = normalize_attribute_value(ckey, sp.value)
            if display_val:
                ver = "inferred" if sp.origin == "description_text" and ckey not in (
                    "screen_inches", "refresh_rate", "panel_type", "resolution", "hdmi_2_1", "vrr", "hdr", "operating_system", "weight",
                ) else "verified"
                # Note: structured JSON-LD / API / key-value specs from Akakce descriptiveText/table are deterministic -> verified
                if ":" in sp.value or sp.origin in ("structured", "api") or ckey in (
                    "screen_inches", "refresh_rate", "panel_type", "resolution", "hdmi_2_1", "vrr", "hdr", "operating_system", "weight",
                ):
                    ver = "verified"
                sig = (ckey, display_val.casefold(), raw.page_url)
                if sig not in seen_specs:
                    seen_specs.add(sig)
                    if ver == "verified":
                        structured_keys.add(ckey)
                    specs.append(
                        NormalizedSpec(
                            key=ckey,
                            display_label=attribute_display_label(ckey),
                            display_value=display_val,
                            normalized_value=scalar,
                            unit=unit,
                            raw_name=sp.label,
                            raw_value=sp.value,
                            source_id=source_id,
                            source_label=raw.source_name or raw.source_key,
                            source_url=raw.page_url,
                            checked_at=raw.retrieved_at,
                            verification=ver,
                            confidence=0.80 if raw.aggregator else 0.88,
                        )
                    )
                continue
        unmapped.append(
            UnmappedSpec(
                source_id=source_id,
                source_label=raw.source_name or raw.source_key,
                source_url=raw.page_url,
                raw_name=sp.label,
                raw_value=sp.value,
                checked_at=raw.retrieved_at,
            )
        )

    # Extract explicit cosmetics/peripheral specs from unstructured title/description as inferred (never overriding structured data).
    for label, value in extract_structured_text_specs(raw.name, raw.description):
        ckey = canonical_attribute_key(label)
        if not ckey or ckey in structured_keys:
            continue
        display_val, scalar, unit = normalize_attribute_value(ckey, value)
        if not display_val:
            continue
        sig = (ckey, display_val.casefold(), raw.page_url)
        if sig in seen_specs:
            continue
        seen_specs.add(sig)
        specs.append(
            NormalizedSpec(
                key=ckey,
                display_label=attribute_display_label(ckey),
                display_value=display_val,
                normalized_value=scalar,
                unit=unit,
                raw_name=label,
                raw_value=value,
                source_id=source_id,
                source_label=raw.source_name or raw.source_key,
                source_url=raw.page_url,
                checked_at=raw.retrieved_at,
                verification="inferred",
                confidence=0.68,
            )
        )

    offers: list[NormalizedOffer] = []
    seen_offers: set[tuple[float, str, str]] = set()
    availability = raw.availability
    for off in raw.offers:
        if not availability and off.availability:
            availability = off.availability
        if off.price is None or off.price <= 0:
            continue
        cur = (off.currency or "TRY").upper()
        if cur not in ("TRY", "TL", "₺", ""):
            continue
        offer_url = off.url or raw.url
        seller = off.seller or raw.source_name or raw.source_key
        sig = (round(float(off.price), 2), seller, offer_url)
        if sig in seen_offers:
            continue
        seen_offers.add(sig)
        orig_price = float(off.original_price) if off.original_price and off.original_price > 0 else None
        disc_pct = float(off.discount_pct) if off.discount_pct and 0 < off.discount_pct < 100 else None
        if orig_price and orig_price > float(off.price) and disc_pct is None:
            disc_pct = round((1.0 - float(off.price) / orig_price) * 100.0, 1)
        offers.append(
            NormalizedOffer(
                price_try=float(off.price),
                original_price_try=orig_price,
                discount_pct=disc_pct,
                raw_value=f"{off.price} {cur}",
                seller=seller,
                offer_url=offer_url,
                source_id=source_id,
                source_label=seller,
                observed_on=raw.page_url,
                checked_at=raw.retrieved_at,
                verification="verified",
                confidence=0.82 if not raw.aggregator else 0.80,
            )
        )

    offers.sort(key=lambda o: o.price_try)
    urls = list(dict.fromkeys(u for u in (raw.url, raw.page_url, *(o.offer_url for o in offers if o.offer_url)) if u))
    best_seller = offers[0].seller if offers else None
    note = raw.description[:220] if raw.description else f"Discovered from {raw.source_name or raw.source_key}."

    model_code = raw.model_code
    if model_code and model_code.isdecimal():
        # Aggregators commonly put their catalog SKU into Product.model. Recover
        # only a manufacturer-style model token printed in the product title.
        words = re.findall(r"[A-Za-z0-9-]+", raw.name)
        brand_words = {part.casefold() for part in re.findall(r"[A-Za-z0-9-]+", raw.brand or "")}
        model_code = next((word for word in words if word.casefold() not in brand_words
                           and len(word) >= 5 and re.search(r"[A-Za-z]", word)
                           and re.search(r"\d", word)), None)

    reviews = [SourceDocument(source_url=review.url, model_code=model_code or review.model_code or raw.name,
                              kind="review", mode="live", checked_at=raw.retrieved_at, text=review.text)
               for review in raw.reviews if review.text.strip()]
    return NormalizedCandidate(
        name=raw.name,
        brand=raw.brand,
        model_code=model_code,
        gtin=raw.gtin,
        category_hint=raw.category_hint,
        variants=list(dict.fromkeys(v.strip() for v in raw.variants if v and v.strip()))[:30],
        availability=availability,
        image_url=raw.image_url,
        product_url=raw.url or raw.page_url,
        seller=best_seller,
        note=note,
        source_ids=[raw.source_key],
        source_urls=urls,
        offers=offers,
        reviews=reviews,
        detail_checked_hosts=[urlparse(raw.page_url).hostname] if raw.detail_level == "detail"
                             and urlparse(raw.page_url).hostname else [],
        specs=specs,
        unmapped=unmapped,
    )
