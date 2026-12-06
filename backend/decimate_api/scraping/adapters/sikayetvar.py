"""Read individually attributable complaints from public model pages."""
import re
from urllib.parse import urlsplit

from ...research_models import SourceDocument
from ..html_parse import extract_jsonld_objects
from ..http import RequestBudget, ScrapingHttpClient
from .base import AdapterMetadata
from .generic import GenericAdapter

HOST = "www.sikayetvar.com"


def model_identity(brand: str | None, name: str, code: str | None) -> tuple[str, str] | None:
    words = name.split()
    if not words:
        return None
    brand = (brand or words[0]).strip().lower()
    if not re.fullmatch(r"[a-z0-9-]+", brand):
        return None
    # Some marketplace feeds store their numeric listing ID as model_code.
    # In that case accept only a manufacturer-style token printed in the title.
    tokens = [code] if code and not code.isdecimal() else words[1:2]
    for token in tokens:
        if token and re.fullmatch(r"(?=.*[a-zA-Z])(?=.*\d)[a-zA-Z0-9-]{4,40}", token):
            return brand, token
    return None


class SikayetvarAdapter(GenericAdapter):
    meta = AdapterMetadata(key="sikayetvar", name="Şikayetvar",
                           description="Model-specific user complaints collected after product discovery.",
                           access_method="structured_html")

    def plan_step(self, source, brief, queries, detail_limit):
        return None  # Review enrichment runs once product identities are available.

    async def reviews(self, client: ScrapingHttpClient, brand: str, code: str, budget: RequestBudget):
        listing = await client.get(f"https://{HOST}/{brand}/{code.lower()}", allowed_hosts={HOST}, budget=budget)
        links = []
        for node in extract_jsonld_objects(listing.text):
            link = node.get("url")
            if node.get("@type") != "Article" or not isinstance(link, str):
                continue
            if re.fullmatch(rf"https://www\.sikayetvar\.com/{re.escape(brand)}/[a-z0-9-]+", link) and link not in links:
                links.append(link)
        for link in links[:3]:
            page = await client.get(link, allowed_hosts={HOST}, budget=budget)
            if urlsplit(page.final_url).path.rstrip("/") != urlsplit(link).path:
                continue
            for article in extract_jsonld_objects(page.text):
                body = article.get("text") or article.get("articleBody")
                if article.get("@type") != "Article" or article.get("url") != link or not isinstance(body, str):
                    continue
                if re.search(rf"(?<![\w-]){re.escape(code)}(?![\w-])", body, re.I):
                    yield SourceDocument(source_url=link, model_code=code, kind="review", mode="live",
                                         checked_at=page.retrieved_at, text=body.strip())
                    break

    async def test_connection(self, client, source, category="television", query=None):
        sample = [r async for r in self.reviews(client, "onvo", "55VQ90F3UA", RequestBudget(4))]
        return {"ok": bool(sample), "status": "operational" if sample else "error",
                "listings_found": len(sample), "sample_products": [], "robots_allowed": True,
                "error": None if sample else "No model-matched complaint found on the sample page."}
