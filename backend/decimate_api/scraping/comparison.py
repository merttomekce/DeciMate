from typing import Any

from ..compatibility import PRICE_MAX_AGE, resolve_observation
from ..research_models import Research, normalize_availability_label, now
from .attributes import attribute_display_label, canonical_attribute_key, category_attributes
from .normalize import _is_noisy_unmapped_spec


def build_comparison(research: Research) -> dict[str, Any]:
    # Include user-shortlisted products if any exist; otherwise all viable (active/shortlisted) products
    saved = [c for c in research.candidates if c.on_shortlist and c.status != "eliminated"]
    viable = [c for c in research.candidates if c.status in ("active", "shortlisted")]
    selected = saved or viable

    at = now()
    cat_keys = list(category_attributes(research.brief.category))
    req_keys = [canonical_attribute_key(r.name) or r.name.casefold() for r in research.brief.requirements]
    observed_keys = [
        attr.key or ("wearing_style" if attr.name.casefold() in ("türü", "turu", "tipi") else canonical_attribute_key(attr.name)) or attr.name.casefold()
        for c in selected
        for attr in c.attributes
        if attr.key not in ("seller_offer", "original_price", "discount_pct", "variants")
        and not _is_noisy_unmapped_spec(attr.name, attr.value)
    ]
    all_attr_keys = list(dict.fromkeys([*cat_keys, *req_keys, *observed_keys]))
    # Ensure price & screen are always first standard rows if applicable
    spec_keys = [k for k in all_attr_keys if k not in ("screen_inches", "seller_offer")]

    rows: list[dict[str, Any]] = []

    def _cell(display: str, status: str, source_url: str | None = None, source_label: str | None = None) -> dict[str, Any]:
        return {"display": display, "status": status, "source_url": source_url, "source_label": source_label}

    # Price row
    price_cells: dict[str, Any] = {}
    for c in selected:
        obs = resolve_observation(c, "price_try", at=at)
        ev = next((e for e in c.evidence if e.id in obs.evidence_ids), None)
        retailer = c.retailer_name or c.seller
        link = c.retailer_product_url or (ev.source_url if ev else None) or c.comparison_product_url or c.product_url
        if obs.value is not None:
            price_cells[c.id] = _cell(f"{obs.value:,.0f} TL", "verified", link, retailer or (ev.source_label if ev else None))
        elif obs.issue and "conflicting" in obs.issue.lower():
            price_cells[c.id] = _cell("Conflicting", "conflicting", link, ev.source_label if ev else None)
        elif obs.issue and "historical" in obs.issue.lower():
            old = next((e for e in c.evidence if e.field == "price_try" and e.value is not None), None)
            price_cells[c.id] = _cell(f"{old.value:,.0f} TL (historical)" if old and old.value else "Historical", "unverified", old.source_url if old else None, old.source_label if old else None)
        else:
            price_cells[c.id] = _cell("Unavailable", "unavailable")
    rows.append({
        "key": "price_try",
        "label": "Price",
        "has_difference": len({v["display"] for v in price_cells.values()}) > 1,
        "cells": price_cells,
    })

    # Seller row
    seller_cells = {
        c.id: _cell(
            c.retailer_name or c.seller or "—",
            "verified" if (c.retailer_name or c.seller) else "unavailable",
            c.retailer_product_url or c.comparison_product_url or c.product_url,
            c.retailer_name or c.seller,
        )
        for c in selected
    }
    rows.append({
        "key": "seller",
        "label": "Seller",
        "has_difference": len({v["display"] for v in seller_cells.values()}) > 1,
        "cells": seller_cells,
    })

    # Screen size row (present for display categories or whenever any candidate has screen evidence)
    if research.brief.category in ("television", "laptop", "smartphone", "monitor") or any(
        any(e.field == "screen_inches" for e in c.evidence) for c in selected
    ):
        scr_cells: dict[str, Any] = {}
        for c in selected:
            obs = resolve_observation(c, "screen_inches", at=at)
            ev = next((e for e in c.evidence if e.id in obs.evidence_ids), None)
            if obs.value is not None:
                scr_cells[c.id] = _cell(f"{obs.value:g} in", "verified", ev.source_url if ev else None, ev.source_label if ev else None)
            elif obs.issue and "conflicting" in obs.issue.lower():
                scr_cells[c.id] = _cell("Conflicting", "conflicting", ev.source_url if ev else None)
            else:
                scr_cells[c.id] = _cell("Unavailable", "unavailable")
        rows.append({
            "key": "screen_inches",
            "label": "Screen size",
            "has_difference": len({v["display"] for v in scr_cells.values()}) > 1,
            "cells": scr_cells,
        })

    # Customer review insights (kept strictly separate from verified technical specifications)
    if any(c.review_summary or c.average_review_rating is not None for c in selected):
        rev_cells: dict[str, Any] = {}
        for c in selected:
            if c.review_summary:
                prefix = f"{c.average_review_rating:g}/5 · " if c.average_review_rating is not None else ""
                cnt = f" ({c.review_count} reviews)" if c.review_count else ""
                sent = f"{(c.overall_review_sentiment or '').capitalize()}{cnt}: " if c.overall_review_sentiment else ""
                rev_cells[c.id] = _cell(f"{prefix}{sent}{c.review_summary}"[:240], "inferred")
            elif c.average_review_rating is not None:
                cnt = f" ({c.review_count} ratings)" if c.review_count else ""
                rev_cells[c.id] = _cell(f"{c.average_review_rating:g}/5{cnt} — no written review text", "inferred")
            else:
                rev_cells[c.id] = _cell("No public reviews", "unavailable")
        rows.append({
            "key": "customer_reviews",
            "label": "Customer reviews",
            "has_difference": len({v["display"] for v in rev_cells.values()}) > 1,
            "cells": rev_cells,
        })

    # Dynamic category & brief attributes
    for key in spec_keys:
        cells: dict[str, Any] = {}
        any_present = False
        for c in selected:
            matches = [
                a for a in c.attributes
                if (a.key and a.key == key)
                or canonical_attribute_key(a.name) == key
                or a.name.casefold() == key
                or (key == "wearing_style" and a.name.casefold() in ("türü", "turu", "tipi"))
            ]
            if not matches:
                cells[c.id] = _cell("Unavailable", "unavailable")
                continue
            any_present = True
            conflicts = [m for m in matches if m.verification == "conflicting"]
            if conflicts:
                vals = " / ".join(dict.fromkeys(m.value for m in conflicts))
                cells[c.id] = _cell(f"Conflicting ({vals})", "conflicting", conflicts[0].source_url, conflicts[0].source_label)
            else:
                best = next((m for m in matches if m.verification == "verified"), matches[0])
                display = normalize_availability_label(best.value) if key == "availability" else best.value
                if not display:
                    cells[c.id] = _cell("Unavailable", "unavailable")
                else:
                    cells[c.id] = _cell(display, best.verification, best.source_url, best.source_label)
        # Keep category rows even when partially unavailable; drop unrequested non-category rows if wholly unavailable
        if any_present or key in category_attributes(research.brief.category) or key in req_keys:
            rows.append({
                "key": key,
                "label": attribute_display_label(key),
                "has_difference": len({v["display"] for v in cells.values() if v["status"] != "unavailable"}) > 1
                or (any(v["status"] != "unavailable" for v in cells.values()) and any(v["status"] == "unavailable" for v in cells.values())),
                "cells": cells,
            })

    return {
        "research_id": research.id,
        "category": research.brief.category,
        "candidates": [
            {
                "id": c.id,
                "name": c.name,
                "brand": c.brand,
                "model_code": c.model_code,
                "image_url": c.image_url,
                "status": c.status,
                "on_shortlist": c.on_shortlist,
                "product_url": c.product_url,
            }
            for c in selected
        ],
        "rows": rows,
        "stale_price_window_hours": int(PRICE_MAX_AGE.total_seconds() // 3600),
    }
