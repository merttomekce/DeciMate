"""Review lookup for connected shopping chat. The model chooses IDs, never fetch URLs."""
import re
from urllib.parse import urlparse

from ..passage_search import search_passages
from ..research_models import Candidate, Research, SourceDocument, SourcePassage, now
from ..research_store import ResearchStore
from ..review_agent import latest_reviews
from ..scraping.adapters import get_adapter
from ..scraping.engine import DiscoveryCoordinator
from ..scraping.http import AccessRestrictedError, BudgetExceededError, RequestBudget, ScrapingError
from ..scraping.models import NormalizedCandidate, RawReview
from ..scraping.normalize import normalize_listing
from ..scraping.review_analyzer import analyze_candidate_reviews
from .config import ModelConnection
from .gateway import ModelGatewayPort

REVIEW_QUERY = re.compile(r"\b(?:yorum\w*|reviews?|feedback|şikayet\w*|sikayet\w*|kullanıcı deneyim\w*)\b", re.I)
RATING_QUERY = re.compile(r"\b(?:puan\w*|ratings?|stars?|yıldız\w*|yildiz\w*|derecelendirme\w*)\b", re.I)


def review_targets(research: Research, visible_ids: list[str], requested: list[str], query: str) -> list[Candidate]:
    if not research.confirmed or research.result_source == "used":
        return []
    by_id = {c.id: c for c in research.candidates if c.model_code and not c.listing_id
             and not c.withdrawn and c.status != "eliminated" and c.id in visible_ids}
    if requested:
        return [by_id[key] for key in dict.fromkeys(requested) if key in by_id][:3]
    options = [by_id[key] for key in visible_ids if key in by_id]
    named = [c for c in options if c.model_code.casefold() in query.casefold() or c.name.casefold() in query.casefold()]
    return (named or [c for c in options if c.on_shortlist or c.id == research.selection] or options)[:3]


def review_passages(store: ResearchStore, research_id: str, owner: str, candidate: Candidate,
                    query: str) -> list[SourcePassage]:
    """A generic question like 'yorumlar?' need not share tokens with the review text."""
    records = store.list_passages(research_id, owner, candidate.model_code) or []
    at = now()
    scoped = [p for p in records if p.candidate_id == candidate.id and p.mode != "fixture" and p.checked_at <= at]
    # A review may span several stored paragraphs. Keep the original passage IDs
    # for chat citations and sample only one excerpt per review URL.
    reviews = latest_reviews(candidate.model_code, scoped)
    ranked = search_passages(reviews, query, 15)
    seen = set()
    seen_urls = set()
    result = []
    for passage in [*ranked, *reviews]:
        key = " ".join(passage.text.casefold().split())
        if key not in seen and passage.source_url not in seen_urls:
            seen.add(key)
            seen_urls.add(passage.source_url)
            result.append(passage)
            if len(result) == 15:
                break
    ratings = sorted((p for p in scoped if p.kind == "rating"), key=lambda p: p.checked_at, reverse=True)
    return ratings[:1] + result


async def fetch_missing(coordinator: DiscoveryCoordinator, candidates: list[Candidate], *,
                        verified_urls: dict[str, set[str]] | None = None) -> list[tuple[str, SourceDocument]]:
    sources = {urlparse(s.base_url).hostname: s for s in coordinator.scraping_store.list_sources() if s.enabled}
    client = coordinator.make_client()
    docs = []
    budget = RequestBudget(6)
    restricted = set()
    try:
        for candidate in candidates:
            checked = set()
            urls = dict.fromkeys([candidate.product_url, *candidate.source_urls])
            for url in filter(None, urls):
                if verified_urls is not None and url not in verified_urls.get(candidate.id, set()):
                    continue
                src = sources.get(urlparse(url).hostname)
                if not src or src.key in restricted or src.key in checked or not (adapter := get_adapter(src.adapter)):
                    continue
                try:
                    raw = await adapter.enrich_url(client, src, url, budget)
                except BudgetExceededError:
                    return docs
                except AccessRestrictedError:
                    restricted.add(src.key)
                    continue
                except ScrapingError:
                    continue
                if not raw or raw.model_code != candidate.model_code:
                    continue
                checked.add(src.key)
                norm = normalize_listing(raw, src.id)
                docs.extend((candidate.id, doc) for doc in [*norm.ratings, *norm.reviews])
                if norm.average_review_rating is not None and (candidate.average_review_rating is None or len(candidate.discovery_sources) <= 1):
                    candidate.average_review_rating = norm.average_review_rating
                if norm.review_count is not None and (candidate.review_count is None or len(candidate.discovery_sources) <= 1):
                    candidate.review_count = norm.review_count
                if norm.reviews:
                    break
    finally:
        await client.aclose()
    return docs


async def summarize_retrieved(gateway: ModelGatewayPort, connection: ModelConnection, category: str,
                               candidates: list[Candidate], passages: dict[str, list[SourcePassage]]) -> None:
    batch = []
    for candidate in candidates:
        reviews = [RawReview(url=str(p.source_url), model_code=p.model_code, text=p.text)
                   for p in passages[candidate.id] if p.kind == "review"]
        batch.append(NormalizedCandidate(
            name=candidate.name, model_code=candidate.model_code, collected_reviews=reviews,
            average_review_rating=candidate.average_review_rating, review_count=candidate.review_count,
        ))
    await analyze_candidate_reviews(gateway, connection, category, batch)
    for candidate, result in zip(candidates, batch, strict=True):
        for field in ("review_summary", "overall_review_sentiment", "positive_aspects", "negative_aspects",
                      "common_complaints", "review_analysis_confidence"):
            setattr(candidate, field, getattr(result, field))
