"""Amazon product identity shared by discovery, refresh and passage retrieval."""
import re
from urllib.parse import urlparse


def product_asin(url: str) -> str | None:
    match = re.search(r"/(?:dp|product-reviews|gp/product)/([A-Z0-9]{10})(?:/|$)", urlparse(url).path, re.I)
    return match[1].upper() if match else None


def amazon_asin(url: str | None) -> str | None:
    if url and urlparse(url).hostname in {"www.amazon.com.tr", "amazon.com.tr"}:
        return product_asin(url)
    return None


def conflicting_asin(model: str | None, url: str | None) -> bool:
    asin = amazon_asin(url)
    return bool(asin and model and re.fullmatch(r"B0[A-Z0-9]{8}", model, re.I) and asin != model.upper())
