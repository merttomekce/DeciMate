"""Application settings. Everything is overridable with DECIMATE_* env vars.

Model API keys are deliberately NOT settings: they only ever live in the
in-memory session store (see ``decimate_api.llm.sessions``).
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

# Fixed by product decision: changing the chat LLM must never change this.
EMBEDDING_MODEL = "Qwen/Qwen3-Embedding-0.6B"
EMBEDDING_DIM = 1024


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DECIMATE_", env_file=".env", extra="ignore")

    # --- persistence -------------------------------------------------------
    database_url: str = "sqlite:///./data/decimate.db"
    qdrant_url: str | None = None  # e.g. http://localhost:6333
    qdrant_path: str | None = "./data/qdrant"  # embedded mode when no URL is set
    qdrant_collection: str = "decimate_evidence"

    # --- web / session -----------------------------------------------------
    cors_origins: list[str] = ["http://127.0.0.1:5173", "http://localhost:5173"]
    cookie_secure: bool = False  # set true behind HTTPS
    cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    session_ttl_minutes: int = 120  # server-enforced lifetime of LLM credentials
    owner_cookie_days: int = 365

    # --- LLM endpoint policy ----------------------------------------------
    # The backend calls user-supplied base URLs. Keep true for a local setup;
    # set false on a shared deployment so private/loopback hosts are refused.
    allow_private_llm_endpoints: bool = True
    allow_private_fetch_urls: bool = False

    # --- research ----------------------------------------------------------
    search_provider: Literal["tavily", "searxng", "none"] = "none"
    tavily_api_key: str | None = None
    searxng_url: str | None = None
    search_country: str = "tr"
    price_freshness_hours: int = 24
    min_evidence_confidence: float = 0.6
    max_questions_per_turn: int = 3
    target_candidates_min: int = 6
    target_candidates_max: int = 10
    max_search_queries: int = 4
    max_results_per_query: int = 8
    max_pages_per_run: int = 24
    fetch_timeout_seconds: int = 30
    max_investigation_rounds: int = 1
    evidence_reuse_hours: int = 24  # skip refetching a URL fetched within this window
    page_text_limit: int = 30000  # characters sent to the extractor

    # --- RAG ---------------------------------------------------------------
    rag_enabled: bool = True

    # --- Admin Monitoring (disabled / fail-closed unless configured) -------
    admin_token: str | None = None
    admin_username: str = "admin"
    admin_password: str | None = None
    admin_session_ttl_minutes: int = 60

    # --- Source discovery (shared scraping engine) -------------------------
    discovery_enabled: bool = True
    auto_start_research: bool = True  # start discovery as soon as the user confirms the brief
    bot_user_agent: str = "DeciMateResearchBot/0.2 (+https://github.com/decimate; research assistant, low-volume)"
    bot_robots_token: str = "DeciMateResearchBot"
    discovery_http_timeout_seconds: int = 25
    discovery_max_response_bytes: int = 4_000_000
    discovery_blocked_cooldown_minutes: int = 360  # do not hit a source that presented a challenge
    discovery_detail_pages_per_source: int = 6
    robots_cache_minutes: int = 360

    # Amazon Creators API (official; PA-API 5.0 was retired). Credentials are issued in
    # Amazon Associates Central. They are read from the environment only, never stored in the DB.
    amazon_creators_credential_id: str | None = None
    amazon_creators_credential_secret: str | None = None
    amazon_partner_tag: str | None = None
    amazon_creators_token_url: str = "https://api.amazon.co.uk/auth/o2/token"
    amazon_creators_api_url: str = "https://creatorsapi.amazon/catalog/v1/searchItems"
    amazon_creators_scope: str = "creatorsapi::default"


@lru_cache
def get_settings() -> Settings:
    return Settings()
