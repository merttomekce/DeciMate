"""Deterministic normalization of raw scraped listings preserving source provenance."""

from __future__ import annotations

from .attributes import attribute_display_label, canonical_attribute_key, normalize_attribute_value
from .models import NormalizedCandidate, NormalizedOffer, NormalizedSpec, RawProductListing, UnmappedSpec


def normalize_listing(raw: RawProductListing, source_id: str) -> NormalizedCandidate:
    specs: list[NormalizedSpec] = []
    unmapped: list[UnmappedSpec] = []
    seen_specs: set[tuple[str, str, str]] = set()

    for sp in raw.specs:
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
                origin=sp.origin,
            )
        )

    offers: list[NormalizedOffer] = []
    seen_offers: set[tuple[float, str, str]] = set()
    for off in raw.offers:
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
        offers.append(
            NormalizedOffer(
                price_try=float(off.price),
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

    return NormalizedCandidate(
        name=raw.name,
        brand=raw.brand,
        model_code=raw.model_code,
        gtin=raw.gtin,
        image_url=raw.image_url,
        product_url=raw.url or raw.page_url,
        seller=best_seller,
        note=note,
        source_ids=[raw.source_key],
        source_urls=urls,
        offers=offers,
        specs=specs,
        unmapped=unmapped,
    )
