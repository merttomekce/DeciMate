"""Cross-source product identity matching, variant guard, deduplication, and conflict detection."""

from __future__ import annotations

import re

from ..budget_intent import normalized
from .models import NormalizedCandidate
from .amazon_identity import amazon_asin

_STOP = {
    "tv", "smart", "inch", "inches", "in", "4k", "uhd", "led", "hd", "fhd", "the", "and", "with",
    "televizyon", "akilli", "akıllı", "ekran", "cm", "gb", "tb", "ram", "ssd", "laptop", "notebook",
    "dizustu", "dizüstü", "bilgisayar", "kulaklik", "kulaklık", "bluetooth", "wireless", "uydu", "alicili",
    "adet", "urun", "ürün", "fiyati", "fiyatı", "en", "ucuz", "turkiye", "türkiye", "garantili",
    "orijinal", "kargo", "bedava", "yeni", "set", "serisi",
}
_UNIT_TOKEN_RE = re.compile(r"^\d+(?:ml|gr|g|kg|cm|mm|m|gb|tb|mb|hz|mah|spf|in|inc|inch|saat|h|w|v|adet|li|lu|yas|p|k)$")
_GENERIC_TECH_MODEL_TOKENS = {"ddr4", "ddr5", "wifi6", "hdmi2", "ip67", "ip68", "usb3", "typec", "rgb"}


def _tokens(text: str) -> list[str]:
    clean = (
        normalized(text)
        .replace("l'oréal", "loreal")
        .replace("l’oréal", "loreal")
        .replace("l'oreal", "loreal")
        .replace("l’oreal", "loreal")
        .replace("é", "e")
        .replace("è", "e")
        .replace("ê", "e")
        .replace("'", "")
        .replace("’", "")
    )
    clean = re.sub(r"(\d)(ml|gr|kg|cm|mm|gb|tb|mb|hz|mah|spf|in|inc|inch|adet)\b", r"\1 \2", clean)
    return [t for t in re.findall(r"[a-z0-9]+", clean) if t not in _STOP]


def _model_tokens(*texts: str | None) -> set[str]:
    out: set[str] = set()
    for text in texts:
        raw_clean = normalized(text or "").replace("'", "")
        for tok in re.findall(r"[a-z0-9]+", raw_clean):
            if tok in _STOP or tok in _GENERIC_TECH_MODEL_TOKENS or _UNIT_TOKEN_RE.match(tok):
                continue
            if len(tok) >= 4 and re.search(r"\d", tok) and re.search(r"[a-z]", tok):
                out.add(tok)
    return out


def _screen_sizes(name: str) -> set[str]:
    return {m.group(1) for m in re.finditer(r"\b(\d{2})(?:\s*(?:in[cç]?|inch|\"|″|ekran))?\b", normalized(name)) if 24 <= int(m.group(1)) <= 115}


def _storage_sizes(name: str) -> set[str]:
    return {m.group(1) for m in re.finditer(r"\b(\d{2,4})\s*(?:gb|tb)\b", normalized(name))}


def _volume_sizes(name: str) -> set[str]:
    return {m.group(1) for m in re.finditer(r"\b(\d{1,4})\s*(?:ml|gr|g)\b", normalized(name))}


def same_normalized_product(a: NormalizedCandidate, b: NormalizedCandidate) -> bool:
    """True only when identifiers match reliably and key variants (screen size, storage, volume) agree."""
    # A shared series/CPU token cannot override two distinct Amazon product IDs.
    a_asins = {code for url in [a.product_url, *a.source_urls] if (code := amazon_asin(url))}
    b_asins = {code for url in [b.product_url, *b.source_urls] if (code := amazon_asin(url))}
    if a_asins and b_asins and a_asins != b_asins:
        return False
    sa, sb = _screen_sizes(a.name), _screen_sizes(b.name)
    if sa and sb and sa != sb:
        return False
    sta, stb = _storage_sizes(a.name), _storage_sizes(b.name)
    if sta and stb and sta != stb:
        return False
    va, vb = _volume_sizes(a.name), _volume_sizes(b.name)
    if va and vb and va != vb:
        return False

    ga = re.sub(r"\D", "", a.gtin or "")
    gb = re.sub(r"\D", "", b.gtin or "")
    if len(ga) >= 8 and len(gb) >= 8:
        return ga == gb

    ma = _model_tokens(a.name, a.model_code)
    mb = _model_tokens(b.name, b.model_code)
    if ma and mb:
        for x in ma:
            for y in mb:
                if x == y or (min(len(x), len(y)) >= 5 and (x in y or y in x)):
                    return True
        return False

    ta, tb = set(_tokens(a.name)), set(_tokens(b.name))
    if not ta or not tb:
        return False
    jaccard = len(ta & tb) / len(ta | tb)
    brands_match = bool(
        a.brand and b.brand
        and _tokens(a.brand) == _tokens(b.brand)
    )
    return jaccard >= (0.75 if brands_match else 0.80)


def _spec_sig_val(val: float | str | bool | None, display: str) -> str:
    if isinstance(val, float):
        return f"{val:.1f}"
    if isinstance(val, bool):
        return "true" if val else "false"
    return " ".join(normalized(str(val or display)).split())


def merge_normalized_candidates(items: list[NormalizedCandidate]) -> tuple[list[NormalizedCandidate], int, int]:
    """Merge duplicate candidates across sources and mark conflicting verified attributes."""
    merged: list[NormalizedCandidate] = []
    dupes = 0

    for item in items:
        target = next((existing for existing in merged if same_normalized_product(existing, item)), None)
        if target is None:
            merged.append(item.model_copy(deep=True))
            continue

        dupes += 1
        if not target.brand and item.brand:
            target.brand = item.brand
        if not target.model_code and item.model_code:
            target.model_code = item.model_code
        if not target.gtin and item.gtin:
            target.gtin = item.gtin
        if not target.image_url and item.image_url:
            target.image_url = item.image_url
        if not target.product_url and item.product_url:
            target.product_url = item.product_url
        if not target.category_hint and item.category_hint:
            target.category_hint = item.category_hint
        if not target.availability and item.availability:
            target.availability = item.availability
        if item.variants:
            target.variants = list(dict.fromkeys([*target.variants, *item.variants]))[:30]

        existing_specs = {(s.key, s.display_value.casefold(), s.source_url) for s in target.specs}
        for sp in item.specs:
            sig = (sp.key, sp.display_value.casefold(), sp.source_url)
            if sig not in existing_specs:
                existing_specs.add(sig)
                target.specs.append(sp)

        by_retailer: dict[str, int] = {
            (o.seller or o.source_label or "").casefold(): idx
            for idx, o in enumerate(target.offers)
        }
        for ov in item.offers:
            sig = (ov.seller or ov.source_label or "").casefold()
            if sig not in by_retailer:
                by_retailer[sig] = len(target.offers)
                target.offers.append(ov)
            else:
                idx = by_retailer[sig]
                cur = target.offers[idx]
                if (ov.is_direct_retailer_url and not cur.is_direct_retailer_url) or (
                    ov.is_direct_retailer_url == cur.is_direct_retailer_url and ov.price_try < cur.price_try
                ):
                    target.offers[idx] = ov
        target.offers.sort(key=lambda o: (o.price_try, not o.is_direct_retailer_url))
        if not target.comparison_product_url and item.comparison_product_url:
            target.comparison_product_url = item.comparison_product_url
        if not target.discovery_source and item.discovery_source:
            target.discovery_source = item.discovery_source
        target.discovery_sources = list(dict.fromkeys([*target.discovery_sources, *item.discovery_sources]))
        if target.offers:
            best_offer = target.offers[0]
            target.retailer_name = best_offer.seller
            target.seller = best_offer.seller
            target.original_offer_url = best_offer.original_offer_url or target.original_offer_url
            target.retailer_product_url = best_offer.offer_url if (best_offer.is_direct_retailer_url and best_offer.offer_url) else None
            if not target.retailer_product_url:
                best_direct = next((o for o in target.offers if o.is_direct_retailer_url and o.offer_url), None)
                if best_direct is not None:
                    target.retailer_product_url = best_direct.offer_url
                    target.retailer_name = best_direct.seller
                    target.seller = best_direct.seller
                    target.original_offer_url = best_direct.original_offer_url or target.original_offer_url
            target.product_url = target.retailer_product_url or target.comparison_product_url or target.product_url
        elif not target.retailer_product_url and item.retailer_product_url:
            target.retailer_product_url = item.retailer_product_url
            target.retailer_name = target.retailer_name or item.retailer_name
            target.seller = target.retailer_name
            target.original_offer_url = target.original_offer_url or item.original_offer_url

        target.source_ids = list(dict.fromkeys([*target.source_ids, *item.source_ids]))
        target.source_urls = list(dict.fromkeys([*target.source_urls, *item.source_urls]))
        target.detail_checked_hosts = list(dict.fromkeys([*target.detail_checked_hosts,
                                                          *item.detail_checked_hosts]))
        target.unmapped.extend(item.unmapped)
        target.ratings.extend(item.ratings)
        existing_reviews = {" ".join(r.text.split()).casefold() for r in target.reviews}
        for review in item.reviews:
            r_norm = " ".join(review.text.split()).casefold()
            if r_norm and r_norm not in existing_reviews:
                existing_reviews.add(r_norm)
                target.reviews.append(review)

        existing_raw_reviews = {" ".join(r.text.split()).casefold() for r in target.collected_reviews}
        for rev in item.collected_reviews:
            r_norm = " ".join(rev.text.split()).casefold()
            if r_norm and r_norm not in existing_raw_reviews:
                existing_raw_reviews.add(r_norm)
                target.collected_reviews.append(rev)

        same_source = bool(set(target.source_ids) & set(item.source_ids))
        if item.average_review_rating is not None and 0 < item.average_review_rating <= 5:
            if target.average_review_rating is None:
                target.average_review_rating = item.average_review_rating
                target.review_count = max(item.review_count or 0, len(target.collected_reviews)) or None
            elif not same_source:
                w1 = target.review_count or len(target.collected_reviews) or 1
                w2 = item.review_count or len(item.collected_reviews) or 1
                target.average_review_rating = round(
                    (target.average_review_rating * w1 + item.average_review_rating * w2) / (w1 + w2),
                    2,
                )
                target.review_count = max(w1 + w2, len(target.collected_reviews))
            else:
                target.review_count = max(
                    target.review_count or 0,
                    item.review_count or 0,
                    len(target.collected_reviews),
                ) or None
        elif item.review_count is not None or target.collected_reviews:
            target.review_count = max(
                target.review_count or 0,
                item.review_count or 0,
                len(target.collected_reviews),
            ) or None

    conflicts_count = 0
    for cand in merged:
        by_key: dict[str, set[str]] = {}
        for sp in cand.specs:
            if sp.verification == "verified":
                by_key.setdefault(sp.key, set()).add(_spec_sig_val(sp.normalized_value, sp.display_value))
        cand.conflicts = sorted(k for k, vals in by_key.items() if len(vals) > 1)
        conflicts_count += len(cand.conflicts)
        if cand.conflicts:
            conflict_set = set(cand.conflicts)
            for sp in cand.specs:
                if sp.key in conflict_set and sp.verification == "verified":
                    sp.verification = "conflicting"

    return merged, dupes, conflicts_count
