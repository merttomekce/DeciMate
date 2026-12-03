"""Bounded reads from the public HiFiBerry product, review and citation endpoints."""
import json
import subprocess
from html.parser import HTMLParser

from .research_models import SourceDocument, now


BASE = "https://www.hifiberry.com/wp-json"
MAX_REVIEWS = 5


class SourceUnavailable(Exception):
    pass


def _read(path: str):
    try:
        result = subprocess.run([
            "curl", "--disable", "--fail", "--silent", "--show-error", "--max-time", "8",
            "--max-filesize", "1000000", BASE + path,
        ], capture_output=True, check=True, timeout=10)
        return json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise SourceUnavailable("HiFiBerry could not supply a valid source response.") from exc


class _ReviewText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)

    def handle_starttag(self, tag, attrs):
        if tag in ("br", "p"):
            self.parts.append(" ")


def _text(html) -> str:
    parser = _ReviewText()
    if isinstance(html, str):
        parser.feed(html)
        parser.close()
    return " ".join("".join(parser.parts).split())


def fetch_reviews(product_id: int, model_code: str) -> list[SourceDocument]:
    product = _read(f"/wc/store/v1/products/{product_id}")
    if not isinstance(product, dict):
        raise SourceUnavailable("Invalid product record.")
    if (product.get("id") != product_id or product.get("sku") != model_code
            or product.get("type") != "simple" or product.get("variations")):
        raise ValueError("The product must be a single variant with the exact candidate SKU.")
    entries = _read(f"/wc/store/v1/products/reviews?product_id={product_id}&per_page={MAX_REVIEWS}")
    if not isinstance(entries, list):
        raise SourceUnavailable("Invalid product reviews response.")
    checked_at = now()
    documents = {}
    for entry in entries[:MAX_REVIEWS]:
        if not isinstance(entry, dict) or entry.get("product_id") != product_id:
            continue
        review_id = entry.get("id")
        if type(review_id) is not int or review_id <= 0 or review_id in documents:
            continue
        path = f"/wp/v2/comments/{review_id}"
        citation = _read(path)
        if not isinstance(citation, dict) or citation.get("id") != review_id or citation.get("post") != product_id:
            continue
        content = citation.get("content")
        body = _text(content.get("rendered")) if isinstance(content, dict) else ""
        if body and body == _text(entry.get("review")):
            documents[review_id] = SourceDocument(
                source_url=BASE + path, model_code=model_code, kind="review", mode="live",
                checked_at=checked_at, text=body,
            )
    return list(documents.values())
