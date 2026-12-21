"""Read public Amazon review cards without including the surrounding UI."""
from __future__ import annotations

import re
from html.parser import HTMLParser
from urllib.parse import urldefrag

from ..models import RawReview
from ..amazon_identity import product_asin


class _Cards(HTMLParser):
    """Collect text only inside named fields, including nested spans and line breaks."""

    def __init__(self) -> None:
        super().__init__()
        self.cards: list[dict[str, str]] = []
        self.stack: list[tuple[str, str]] = []

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        hook = attr.get("data-hook") or ""
        if hook in ("review", "mobley-review-content") and not self.stack:
            self.cards.append({"id": attr.get("id") or "", "asin": attr.get("data-asin") or ""})
            self.stack.append((tag, ""))
            return
        if not self.stack or tag in ("img", "input", "br", "hr", "source", "wbr", "meta", "link"):
            return
        card = self.cards[-1]
        field = self.stack[-1][1]
        if hook in ("review-body", "review-collapsed", "review-title", "review-date",
                    "review-star-rating", "cmps-review-star-rating"):
            field = hook
        elif hook.startswith("format-strip"):
            field = "format"
            if asin := product_asin(attr.get("href") or ""):
                card["variant"] = asin
        elif hook.startswith("avp-badge"):
            card["verified"] = "yes"
        elif tag in ("script", "style", "button", "noscript"):
            field = ""
        self.stack.append((tag, field))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        if self.stack and (field := self.stack[-1][1]):
            card = self.cards[-1]
            card[field] = card.get(field, "") + " " + data


def parse_rating(raw_text: str | None) -> float | None:
    if not raw_text:
        return None
    clean = raw_text.strip()
    m_tr = re.search(r"(\d+(?:[.,]\d+)?)\s*$", clean)
    m_en = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:out of|üzerinden|/)\s*5", clean, re.I)
    m = m_en or re.search(r"üzerinden\s*(\d+(?:[.,]\d+)?)", clean, re.I) or m_tr
    if not m:
        return None
    try:
        val = float(m.group(1).replace(",", "."))
        return round(val, 2) if 0 < val <= 5.0 else None
    except ValueError:
        return None


def _amazon_format_conflicts(format_text: str, active_variants: list[str]) -> bool:
    if not format_text or not active_variants:
        return False
    fmt_low = format_text.casefold()
    for part in re.split(r"[|•]", fmt_low):
        if ":" not in part:
            continue
        _, _, fval = part.partition(":")
        fval_clean = fval.strip()
        if not fval_clean:
            continue
        # Only reject when another active variant label shares the same dimension prefix or differs cleanly.
        if any(fval_clean == av.strip().casefold() for av in active_variants):
            continue
        if len(fval_clean) >= 2 and any(av.strip().casefold() != fval_clean for av in active_variants):
            return True
    return False


def extract_cards(html: str, url: str, asin: str, variants: list[str]) -> list[RawReview]:
    if "data-hook" not in html or product_asin(url) != asin:
        return []
    parser = _Cards()
    parser.feed(html)
    parser.close()
    reviews = []
    seen = set()
    seen_ids = set()
    for index, raw in enumerate(parser.cards, 1):
        card = {k: " ".join(v.split()) for k, v in raw.items()}
        if any(card.get(k) and card[k].upper() != asin for k in ("asin", "variant")):
            continue
        if _amazon_format_conflicts(card.get("format", ""), variants):
            continue
        body = (card.get("review-body") or card.get("review-collapsed") or "")[:1500]
        anchor = card["id"] if re.fullmatch(r"[\w:-]+", card["id"]) else f"review-{index}"
        if len(body) < 4 or body.casefold() in seen or anchor in seen_ids:
            continue
        seen.add(body.casefold())
        seen_ids.add(anchor)
        reviews.append(RawReview(
            url=f"{urldefrag(url).url}#{anchor}", model_code=asin, text=body,
            rating=parse_rating(card.get("review-star-rating") or card.get("cmps-review-star-rating")),
            title=card.get("review-title", "")[:160] or None,
            date=card.get("review-date", "")[:80] or None,
            verified_purchase=bool(card.get("verified")),
        ))
    return reviews
