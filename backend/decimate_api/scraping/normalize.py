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
from ..research_models import DISCOVERY_SOURCE_NAMES, SourceDocument, normalize_availability_label
from .models import NormalizedCandidate, NormalizedOffer, NormalizedSpec, RawProductListing, RawSpec, UnmappedSpec
from .redirects import COMPARISON_HOSTS, INVALID_RETAILER_HOST_RE, canonical_retailer_name, verify_retailer_product_url

AGGREGATOR_HOSTS = set(COMPARISON_HOSTS)

_NOISY_SPEC_LABEL_RE = re.compile(
    r"(?:veri\s+kategorisi|işleme\s+amaç|isleme\s+amac|çerez|cerez|cookie|kvkk|gizlilik|"
    r"aydınlatma|aydinlatma|kargo|teslimat|iade|taksit|ödeme\s+seçenek|odeme\s+secenek|"
    r"dönem|donem|aylık\s+tutar|aylik\s+tutar|aylık\s+ödeme|aylik\s+odeme|"
    r"^\d+x\s*ay$|"
    r"^(?:tags|etiketler|ürün|urun|market|stok\s+durumu|sku|asin|barkod|gtin|ean|category)$)",
    re.I,
)
_INSTALLMENT_VALUE_RE = re.compile(r"^\d+(?:[.,]\d+)?\s*(?:tl|try|₺)\s*\*?$", re.I)
_WEARING_STYLE_VALUE_RE = re.compile(
    r"\b(?:kulak[\s-]*i[çc]i|in[\s-]*ear|ear[\s-]*buds?|tws|kulak[\s-]*[üu]st[üu]|kulak\s+[üu]zerinde|over[\s-]*ear|on[\s-]*ear|kafa\s+bantl[ıi])\b",
    re.I,
)
_GENERIC_TYPE_LABELS = {"türü", "turu", "tipi", "tip", "type", "style"}
_BOOL_QUESTION_BLUETOOTH_RE = re.compile(r"\bbluetooth\b.*(?:\?|var\s*m[ıi]|deste[ğg]i)", re.I)
_NOISY_SPEC_VALUE_RE = re.compile(r"^(?:https?://|[-–—]+$|yok$|n/a$|belirtilmemiş$|belirtilmemis$)|schema\.org", re.I)
_PROMO_NOTE_RE = re.compile(
    r"(?:en\s+ucuz\s+.+?\s+fiyatlar[ıi]|taksit\s+ve\s+indirimleri\s+ka[çc][ıi]rma|"
    r"akak[çc]e'?de\s+kar[şs][ıi]la[şs]t[ıi]r|fiyatlar[ıi]n[ıi]\s+kar[şs][ıi]la[şs]t[ıi]r)",
    re.I,
)


def _is_noisy_unmapped_spec(label: str, value: str) -> bool:
    l = label.strip()
    v = value.strip()
    if not l or not v or len(v) > 120:
        return True
    if _NOISY_SPEC_LABEL_RE.search(l):
        return True
    if re.search(r"^\d+\s*x\s*ay", l, re.I) and _INSTALLMENT_VALUE_RE.search(v):
        return True
    if _NOISY_SPEC_VALUE_RE.search(v):
        return True
    if v.startswith("{") or v.startswith("["):
        return True
    return False


def _canonical_discovery_source(source_key: str, source_name: str | None) -> str:
    clean = (source_name or source_key or "").strip()
    return DISCOVERY_SOURCE_NAMES.get(clean.casefold(), DISCOVERY_SOURCE_NAMES.get((source_key or "").casefold(), clean))


def _classify_offer_url(url: str | None, *, seller: str | None) -> tuple[bool, str]:
    """Return (is_verified_direct_retailer_url, host). Comparison-site redirects are never direct."""
    if not url:
        return False, ""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    is_direct = verify_retailer_product_url(url, expected_seller=seller, skip_dns=True)
    return is_direct, host


def normalize_listing(raw: RawProductListing, source_id: str) -> NormalizedCandidate:
    is_aggregator = raw.aggregator or ((urlparse(raw.url or raw.page_url).hostname or "").lower() in AGGREGATOR_HOSTS)
    disc_source = _canonical_discovery_source(raw.source_key, raw.source_name)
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
        if _BOOL_QUESTION_BLUETOOTH_RE.search(sp.label):
            val_low = sp.value.strip().casefold()
            norm_bt = "No" if val_low in ("hayır", "hayir", "no", "false", "yok") else ("Yes" if val_low in ("evet", "yes", "true", "var") else sp.value.strip())
            unmapped.append(
                UnmappedSpec(
                    source_id=source_id,
                    source_label=disc_source,
                    source_url=raw.page_url,
                    raw_name="Bluetooth support",
                    raw_value=norm_bt,
                    checked_at=raw.retrieved_at,
                )
            )
            continue
        ckey = canonical_attribute_key(sp.label)
        if not ckey and sp.label.strip().casefold() in _GENERIC_TYPE_LABELS and _WEARING_STYLE_VALUE_RE.search(sp.value):
            ckey = "wearing_style"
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
                            source_label=disc_source,
                            source_url=raw.page_url,
                            checked_at=raw.retrieved_at,
                            verification=ver,
                            confidence=0.80 if is_aggregator else 0.88,
                        )
                    )
                continue
        if _is_noisy_unmapped_spec(sp.label, sp.value):
            continue
        unmapped.append(
            UnmappedSpec(
                source_id=source_id,
                source_label=disc_source,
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
                source_label=disc_source,
                source_url=raw.page_url,
                checked_at=raw.retrieved_at,
                verification="inferred",
                confidence=0.68,
            )
        )

    comparison_url: str | None = (raw.url or raw.page_url) if is_aggregator else None
    offers_by_retailer: dict[str, NormalizedOffer] = {}
    availability = normalize_availability_label(raw.availability)
    for off in raw.offers:
        if not availability and off.availability:
            availability = normalize_availability_label(off.availability)
        if off.price is None or off.price <= 0:
            continue
        cur = (off.currency or "TRY").upper()
        if cur not in ("TRY", "TL", "₺", ""):
            continue
        raw_offer_url = off.url or (None if is_aggregator else raw.url)
        orig_offer_url = off.original_url or raw_offer_url
        clean_seller = off.seller.strip() if off.seller and off.seller.strip() else None
        if is_aggregator:
            if clean_seller and clean_seller.casefold() in {disc_source.casefold(), raw.source_key.casefold()}:
                clean_seller = None
            is_direct, off_host = _classify_offer_url(raw_offer_url, seller=clean_seller)
            if not clean_seller and is_direct and off_host and off_host not in AGGREGATOR_HOSTS:
                clean_seller = off_host.removeprefix("www.")
            seller_name = canonical_retailer_name(clean_seller, raw_offer_url if is_direct else None)
            final_offer_url = raw_offer_url if is_direct else None
        else:
            candidate_url = raw_offer_url or raw.url or raw.page_url
            is_direct = verify_retailer_product_url(candidate_url, expected_seller=None, skip_dns=True)
            seller_name = canonical_retailer_name(clean_seller or disc_source, candidate_url if is_direct else None)
            final_offer_url = candidate_url if is_direct else None
            if not orig_offer_url:
                orig_offer_url = candidate_url
        retailer_key = (seller_name or disc_source).casefold()
        orig_price = float(off.original_price) if off.original_price and off.original_price > 0 else None
        disc_pct = float(off.discount_pct) if off.discount_pct and 0 < off.discount_pct < 100 else None
        if orig_price and orig_price > float(off.price) and disc_pct is None:
            disc_pct = round((1.0 - float(off.price) / orig_price) * 100.0, 1)
        new_off = NormalizedOffer(
            price_try=float(off.price),
            original_price_try=orig_price,
            discount_pct=disc_pct,
            raw_value=f"{off.price} {cur}",
            seller=seller_name,
            offer_url=final_offer_url,
            original_offer_url=orig_offer_url,
            redirect_type=off.redirect_type or ("direct" if is_direct else "unresolved"),
            source_id=source_id,
            source_label=seller_name or disc_source,
            discovery_source=disc_source,
            is_direct_retailer_url=is_direct,
            observed_on=raw.page_url,
            checked_at=raw.retrieved_at,
            verification="verified",
            confidence=0.82 if not is_aggregator else 0.80,
        )
        prev = offers_by_retailer.get(retailer_key)
        if prev is None:
            offers_by_retailer[retailer_key] = new_off
        elif (new_off.is_direct_retailer_url and not prev.is_direct_retailer_url) or (
            new_off.is_direct_retailer_url == prev.is_direct_retailer_url and new_off.price_try < prev.price_try
        ):
            offers_by_retailer[retailer_key] = new_off

    offers = sorted(offers_by_retailer.values(), key=lambda o: (o.price_try, not o.is_direct_retailer_url))
    best_offer = offers[0] if offers else None
    if is_aggregator:
        best_direct = next((o for o in offers if o.is_direct_retailer_url and o.offer_url), None)
        if best_offer and best_offer.is_direct_retailer_url and best_offer.offer_url:
            retailer_name = best_offer.seller
            retailer_product_url = best_offer.offer_url
            original_offer_url = best_offer.original_offer_url
        elif best_direct is not None:
            retailer_name = best_offer.seller if (best_offer and best_offer.seller) else best_direct.seller
            retailer_product_url = best_direct.offer_url if (best_offer and best_offer.seller == best_direct.seller) else None
            original_offer_url = best_offer.original_offer_url if best_offer else best_direct.original_offer_url
        else:
            retailer_name = best_offer.seller if best_offer else None
            retailer_product_url = None
            original_offer_url = best_offer.original_offer_url if best_offer else None
    else:
        retailer_name = best_offer.seller if best_offer else disc_source
        direct_fallback = raw.url or raw.page_url
        retailer_product_url = (best_offer.offer_url if (best_offer and best_offer.is_direct_retailer_url) else None) or (
            direct_fallback if verify_retailer_product_url(direct_fallback, skip_dns=True) else None
        )
        original_offer_url = (best_offer.original_offer_url if best_offer else None) or retailer_product_url

    urls = list(
        dict.fromkeys(
            u
            for u in (retailer_product_url, comparison_url, raw.url, raw.page_url, *(o.offer_url for o in offers[:6] if o.offer_url))
            if u and not INVALID_RETAILER_HOST_RE.search((urlparse(u).hostname or "").lower())
        )
    )
    desc_clean = (raw.description or "").strip()
    note = ""
    if (
        desc_clean
        and desc_clean.casefold() != raw.name.strip().casefold()
        and len(desc_clean) >= 12
        and not _PROMO_NOTE_RE.search(desc_clean)
    ):
        note = desc_clean[:200].rstrip()

    model_code = raw.model_code
    if model_code and model_code.isdecimal():
        # Aggregators commonly put their catalog SKU into Product.model. Recover
        # only a manufacturer-style model token printed in the product title.
        words = re.findall(r"[A-Za-z0-9-]+", raw.name)
        brand_words = {part.casefold() for part in re.findall(r"[A-Za-z0-9-]+", raw.brand or "")}
        model_code = next((word for word in words if word.casefold() not in brand_words
                           and len(word) >= 5 and re.search(r"[A-Za-z]", word)
                           and re.search(r"\d", word)), None)

    deduped_reviews = []
    seen_review_texts: set[str] = set()
    for review in raw.reviews:
        clean_text = " ".join(review.text.split())
        if not clean_text:
            continue
        sig = clean_text.casefold()
        if sig in seen_review_texts:
            continue
        seen_review_texts.add(sig)
        deduped_reviews.append(review.model_copy(update={"text": clean_text}))

    avg_rating = raw.average_rating if (raw.average_rating is not None and 0 < raw.average_rating <= 5) else None
    if avg_rating is None and deduped_reviews:
        rated = [r.rating for r in deduped_reviews if r.rating is not None and 0 < r.rating <= 5]
        if rated:
            avg_rating = round(sum(rated) / len(rated), 2)
    rev_count = (
        max(raw.review_count or 0, len(deduped_reviews))
        if (raw.review_count is not None or deduped_reviews)
        else None
    )

    ratings = []
    if model_code and raw.average_rating is not None and 0 < raw.average_rating <= 5:
        count = f" ({raw.review_count} rating{'s' if raw.review_count != 1 else ''})" if raw.review_count is not None else ""
        ratings.append(SourceDocument(
            source_url=raw.url or raw.page_url, model_code=model_code, kind="rating",
            mode="live", checked_at=raw.retrieved_at,
            text=f"{raw.source_name} · {raw.name} [{model_code}] · Average customer rating "
                 f"(ortalama kullanıcı puanı): {raw.average_rating:g}/5{count}.",
        ))
    reviews = [SourceDocument(source_url=review.url, model_code=model_code or review.model_code or raw.name,
                              kind="review", mode="live", checked_at=review.checked_at or raw.retrieved_at,
                              text=review.text)
               for review in deduped_reviews]
    return NormalizedCandidate(
        name=raw.name,
        brand=raw.brand,
        model_code=model_code,
        gtin=raw.gtin,
        category_hint=raw.category_hint,
        variants=list(dict.fromkeys(v.strip() for v in raw.variants if v and v.strip()))[:30],
        availability=availability,
        image_url=raw.image_url,
        product_url=retailer_product_url or comparison_url or raw.url or raw.page_url,
        seller=retailer_name,
        discovery_source=disc_source,
        discovery_sources=[disc_source],
        retailer_name=retailer_name,
        retailer_product_url=retailer_product_url,
        comparison_product_url=comparison_url,
        original_offer_url=original_offer_url,
        note=note,
        source_ids=[raw.source_key],
        source_urls=urls,
        offers=offers,
        ratings=ratings,
        reviews=reviews,
        collected_reviews=deduped_reviews,
        average_review_rating=avg_rating,
        review_count=rev_count,
        detail_checked_hosts=[urlparse(raw.page_url).hostname] if raw.detail_level == "detail"
                             and urlparse(raw.page_url).hostname else [],
        specs=specs,
        unmapped=unmapped,
    )
