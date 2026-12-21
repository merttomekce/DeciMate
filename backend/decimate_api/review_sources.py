"""Extract attributable reviews from supplied product pages."""
import json
from html.parser import HTMLParser
from urllib.parse import urldefrag, urljoin

from pydantic import BaseModel, Field, HttpUrl, ValidationError

from .research_models import SourceDocument, now
from .scraping.adapters.amazon_reviews import extract_cards
from .scraping.amazon_identity import product_asin


class ReviewPage(BaseModel):
    url: HttpUrl
    html: str = Field(min_length=1, max_length=2_000_000)


class JsonLdScripts(HTMLParser):
    def __init__(self):
        super().__init__()
        self.scripts: list[str] = []
        self.active = False

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            self.active = (dict(attrs).get("type") or "").strip().lower() == "application/ld+json"

    def handle_endtag(self, tag):
        if tag == "script":
            self.active = False

    def handle_data(self, data):
        if self.active:
            self.scripts.append(data)


def _items(value):
    return value if isinstance(value, list) else [value]


def _nodes(value):
    for node in _items(value):
        if isinstance(node, dict):
            yield node
            if "@graph" in node:
                yield from _nodes(node["@graph"])


def extract_reviews(page: ReviewPage, model_code: str, variants: list[str] | None = None) -> list[SourceDocument]:
    if page.url.host in {"amazon.com.tr", "www.amazon.com.tr"}:
        if page.url.username or page.url.password or product_asin(str(page.url)) != model_code:
            return []
        base_url = str(page.url).split("?", 1)[0]
        cards = extract_cards(page.html, base_url, model_code, variants or [])
        if cards:
            checked_at = now()
            return [SourceDocument(source_url=card.url, model_code=model_code, checked_at=checked_at,
                                   text=card.text, kind="review", mode="manual") for card in cards]
    parser = JsonLdScripts()
    parser.feed(page.html)
    parser.close()
    nodes = []
    for script in parser.scripts:
        try:
            nodes.extend(_nodes(json.loads(script)))
        except (ValueError, RecursionError):
            continue
    base = str(page.url)
    by_id = {urljoin(base, n["@id"]): n for n in nodes if isinstance(n.get("@id"), str)}
    reviews = {}
    checked_at = now()
    for product in nodes:
        if "Product" not in _items(product.get("@type")):
            continue
        identity = product.get("model") or product.get("mpn") or product.get("sku")
        if identity != model_code:
            continue
        for review in _items(product.get("review")):
            if not isinstance(review, dict):
                continue
            if set(review) == {"@id"} and isinstance(review["@id"], str):
                review = by_id.get(urljoin(base, review["@id"]), {})
            if "Review" not in _items(review.get("@type")):
                continue
            if reviewed := review.get("itemReviewed"):
                if not isinstance(reviewed, dict):
                    continue
                other_model = reviewed.get("model") or reviewed.get("mpn") or reviewed.get("sku")
                if other_model:
                    if other_model != model_code:
                        continue
                elif not product.get("@id") or reviewed.get("@id") != product["@id"]:
                    continue
            body = review.get("reviewBody")
            ref = review.get("url") or review.get("@id")
            if not isinstance(body, str) or not body.strip() or not isinstance(ref, str) or not ref.strip():
                continue
            try:
                url = HttpUrl(urljoin(base, ref))
            except ValidationError:
                continue
            if url.username or url.password or str(url) == urldefrag(base).url:
                continue
            document = SourceDocument(source_url=url, model_code=model_code, checked_at=checked_at,
                                      text=body, kind="review", mode="manual")
            if str(url) in reviews and reviews[str(url)].text != document.text:
                raise ValueError("The page assigns different review texts to the same citation URL.")
            reviews[str(url)] = document
    return list(reviews.values())
