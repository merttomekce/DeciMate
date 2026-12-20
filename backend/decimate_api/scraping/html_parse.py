"""Stdlib HTML/JSON-LD parsing helpers (zero external HTML parser dependency)."""

from __future__ import annotations

import html as html_lib
import json
import re
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin

_JSONLD_RE = re.compile(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.I | re.S)
_NEXT_DATA_RE = re.compile(r'<script[^>]+id=["\']__NEXT_DATA__["\'][^>]*>(.*?)</script>', re.I | re.S)
_SHIPPING_NOISE_RE = re.compile(
    r"\d[\d.,]*\s*(?:TL|TRY|₺)\s*(?:ve\s+)?(?:üzeri|üstü)\s+kargo[^.!,\n]*|"
    r"kargo\s*(?:ücreti|bedeli)?\s*[:=]?\s*\d[\d.,]*\s*(?:TL|TRY|₺)|"
    r"\d+\s*x\s*\d[\d.,]*\s*(?:TL|TRY|₺)",
    re.I,
)


def strip_shipping_and_installment_text(text: str) -> str:
    return _SHIPPING_NOISE_RE.sub(" ", text)


def extract_nextjs_products(raw_html: str, page_url: str) -> list[dict[str, Any]]:
    """Extract product dicts from Next.js __NEXT_DATA__ across arbitrary storefronts."""
    nd = extract_next_data(raw_html)
    if not nd:
        return []
    out: list[dict[str, Any]] = []
    seen: set[str] = set()

    def _walk(node: Any) -> None:
        if isinstance(node, dict):
            title = node.get("title") or node.get("name") or node.get("productTitle")
            slug = node.get("url") or node.get("slug") or node.get("handle") or node.get("path")
            price = parse_price_try(
                node.get("discountedPrice") or node.get("salePrice") or node.get("minPrice") or node.get("price")
            )
            if isinstance(title, str) and len(title.strip()) >= 4 and price and isinstance(slug, str) and slug.strip():
                abs_u = urljoin(page_url, slug.strip())
                if abs_u.startswith(("http://", "https://")) and abs_u not in seen:
                    seen.add(abs_u)
                    img = node.get("imageUrl") or node.get("image")
                    img_u = urljoin(page_url, str(img)) if isinstance(img, str) and img.strip() else None
                    orig = parse_price_try(node.get("originalPrice") or node.get("listPrice") or node.get("compareAtPrice"))
                    brand = node.get("brandName") or (node.get("brand") if isinstance(node.get("brand"), str) else None)
                    out.append({
                        "name": title.strip(),
                        "url": abs_u,
                        "price": price,
                        "original_price": orig if orig and orig > price else None,
                        "image_url": img_u,
                        "brand": brand.strip() if isinstance(brand, str) and brand.strip() else None,
                    })
            for v in node.values():
                _walk(v)
        elif isinstance(node, list):
            for elem in node:
                _walk(elem)

    _walk(nd)
    return out


def extract_jsonld_objects(raw_html: str) -> list[dict[str, Any]]:
    """Extract and flatten schema.org JSON-LD blocks (handling arrays and @graph)."""
    out: list[dict[str, Any]] = []
    for raw in _JSONLD_RE.findall(raw_html):
        cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", " ", raw.strip())
        if not cleaned:
            continue
        try:
            data = json.loads(cleaned)
        except ValueError:
            continue
        stack: list[Any] = data if isinstance(data, list) else [data]
        while stack:
            item = stack.pop(0)
            if not isinstance(item, dict):
                continue
            out.append(item)
            graph = item.get("@graph")
            if isinstance(graph, list):
                stack.extend(g for g in graph if isinstance(g, dict))
    return out


def extract_next_data(raw_html: str) -> dict[str, Any] | None:
    match = _NEXT_DATA_RE.search(raw_html)
    if not match:
        return None
    try:
        payload = json.loads(match.group(1))
        return payload if isinstance(payload, dict) else None
    except ValueError:
        return None


def parse_price_try(val: Any) -> float | None:
    """Parse Turkish or international numeric prices (e.g. '28.999,50 TL', 28999)."""
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        f = float(val)
        return f if 0 < f < 100_000_000 else None
    if not isinstance(val, str):
        return None
    s = html_lib.unescape(val).replace("TL", "").replace("TRY", "").replace("₺", "").strip()
    m = re.search(r"(\d[\d.\s,]*\d|\d+)", s)
    if not m:
        return None
    raw = re.sub(r"\s+", "", m.group(1))
    # Decide decimal vs thousands separator cleanly
    if "," in raw and "." in raw:
        if raw.rfind(",") > raw.rfind("."):
            raw = raw.replace(".", "").replace(",", ".")
        else:
            raw = raw.replace(",", "")
    elif "," in raw:
        parts = raw.split(",")
        raw = raw.replace(",", ".") if len(parts[-1]) <= 2 else raw.replace(",", "")
    elif "." in raw:
        parts = raw.split(".")
        if len(parts[-1]) == 3 and len(parts) >= 2:
            raw = "".join(parts)
    try:
        num = float(raw)
    except ValueError:
        return None
    return num if 0 < num < 100_000_000 else None


class _SpecPairsParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.pairs: list[tuple[str, str]] = []
        self._in_tr = False
        self._cells: list[str] = []
        self._capture_cell = False
        self._buf: list[str] = []
        self._dt: str | None = None
        self._capture_dl: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t == "tr":
            self._in_tr = True
            self._cells = []
        elif self._in_tr and t in ("th", "td"):
            self._capture_cell = True
            self._buf = []
        elif t == "dt":
            self._capture_dl = "dt"
            self._buf = []
        elif t == "dd":
            self._capture_dl = "dd"
            self._buf = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("th", "td") and self._capture_cell:
            self._cells.append(" ".join("".join(self._buf).split()))
            self._capture_cell = False
        elif t == "tr" and self._in_tr:
            if len(self._cells) >= 2 and self._cells[0] and self._cells[1]:
                self.pairs.append((self._cells[0], self._cells[1]))
            self._in_tr = False
            self._cells = []
        elif t == "dt" and self._capture_dl == "dt":
            self._dt = " ".join("".join(self._buf).split())
            self._capture_dl = None
        elif t == "dd" and self._capture_dl == "dd":
            dd = " ".join("".join(self._buf).split())
            if self._dt and dd:
                self.pairs.append((self._dt, dd))
            self._dt = None
            self._capture_dl = None

    def handle_data(self, data: str) -> None:
        if self._capture_cell or self._capture_dl:
            self._buf.append(data)


def extract_spec_pairs_from_html(raw_html: str) -> list[tuple[str, str]]:
    parser = _SpecPairsParser()
    parser.feed(raw_html)
    seen: set[tuple[str, str]] = set()
    out: list[tuple[str, str]] = []
    for k, v in parser.pairs:
        key = k.strip(" :\n\t")
        val = v.strip()
        if 1 < len(key) <= 70 and 0 < len(val) <= 160 and (key, val) not in seen:
            seen.add((key, val))
            out.append((key, val))
    return out


class _CardParser(HTMLParser):
    """Lightweight parser extracting product list items / cards with anchor, price text, and image."""

    def __init__(self) -> None:
        super().__init__()
        self.cards: list[dict[str, Any]] = []
        self._depth = 0
        self._card_start_depth: int | None = None
        self._card: dict[str, Any] = {}
        self._in_anchor = False
        self._anchor_text: list[str] = []
        self._in_heading = False
        self._heading_text: list[str] = []
        self._text_buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._depth += 1
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        t = tag.lower()
        cls = attr_map.get("class", "").lower()
        has_product_marker = (
            "data-pr" in attr_map
            or bool(re.fullmatch(r"[A-Za-z0-9]{10}", attr_map.get("data-asin", "")))
            or attr_map.get("data-component-type", "").lower() == "s-search-result"
            or "data-product-id" in attr_map
            or "data-sku" in attr_map
            or "product" in attr_map.get("itemtype", "").lower()
        )
        is_card = (
            has_product_marker
            or (t == "li" and "product" in cls)
            or t == "article"
            or (t in ("div", "li") and any(tok in cls for tok in ("product-card", "product-item", "card-wrapper", "grid__item", "s-result-item", "prd", "product")))
        )
        if self._card_start_depth is None and is_card:
            self._card_start_depth = self._depth
            self._card = {
                "href": None, "title": None, "heading": None, "img": None,
                "product_marker": has_product_marker,
            }
            self._text_buf = []
        if self._card_start_depth is not None:
            if t == "a" and attr_map.get("href"):
                href = attr_map["href"]
                if not self._card["href"] or any(m in href for m in (".html", "/dp/", "/products/", "-p-", "/urun/")):
                    self._card["href"] = href
                    if attr_map.get("title"):
                        self._card["title"] = html_lib.unescape(attr_map["title"]).strip()
                self._in_anchor = True
                self._anchor_text = []
            elif t in ("h2", "h3", "h4"):
                self._in_heading = True
                self._heading_text = []
            elif t == "img" and not self._card["img"]:
                src = attr_map.get("data-src") or attr_map.get("src") or ""
                if src and not src.startswith("data:"):
                    self._card["img"] = src

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if self._in_anchor and t == "a":
            txt = " ".join("".join(self._anchor_text).split())
            if txt and not self._card.get("title"):
                self._card["title"] = txt
            self._in_anchor = False
        if self._in_heading and t in ("h2", "h3", "h4"):
            htxt = " ".join("".join(self._heading_text).split())
            if htxt and not self._card.get("heading"):
                self._card["heading"] = htxt
            self._in_heading = False
        if self._card_start_depth is not None and self._depth == self._card_start_depth:
            self._card["full_text"] = " ".join("".join(self._text_buf).split())
            best_title = self._card.get("heading") or self._card.get("title")
            if self._card.get("heading") and self._card.get("title") and len(self._card["title"]) > len(self._card["heading"]) and len(self._card["title"]) <= 180:
                best_title = self._card["title"]
            if self._card.get("href") and best_title:
                self._card["title"] = best_title
                self.cards.append(self._card)
            self._card_start_depth = None
            self._card = {}
        self._depth = max(0, self._depth - 1)

    def handle_data(self, data: str) -> None:
        if self._card_start_depth is not None:
            self._text_buf.append(data)
            if self._in_anchor:
                self._anchor_text.append(data)
            if self._in_heading:
                self._heading_text.append(data)


def extract_product_cards(raw_html: str, page_url: str) -> list[dict[str, Any]]:
    parser = _CardParser()
    parser.feed(raw_html)
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for card in parser.cards:
        href = str(card.get("href") or "")
        if not href or "/click" in href or "/offer/" in href or "/sspa/click" in href:
            continue
        abs_url = urljoin(page_url, href)
        if abs_url in seen or not abs_url.startswith(("http://", "https://")):
            continue
        title = str(card.get("title") or "").strip()
        if len(title) < 4:
            continue
        full_text = strip_shipping_and_installment_text(str(card.get("full_text") or ""))
        prices: list[float] = []
        for m in re.finditer(r"(\d[\d.\s,]*(?:TL|TRY|₺))", full_text, re.I):
            p = parse_price_try(m.group(1))
            if p and p >= 5:
                prices.append(p)
        price = prices[0] if prices else None
        original_price = max(prices) if len(prices) >= 2 and max(prices) > (price or 0) else None
        img = card.get("img")
        img_url = ("https:" + img) if isinstance(img, str) and img.startswith("//") else (urljoin(page_url, img) if isinstance(img, str) else None)
        seen.add(abs_url)
        out.append({"name": title, "url": abs_url, "price": price, "original_price": original_price,
                    "image_url": img_url, "product_marker": card["product_marker"]})
    return out
