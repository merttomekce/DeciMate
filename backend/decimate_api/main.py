from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from os import environ
from pathlib import Path

from fastapi import FastAPI

from .activity import ActivityMiddleware
from .admin import admin_router, make_admin_guard
from .agents.contracts import SpecialistAdapters
from .local_accounts import LocalAccounts, local_account_router
from .listing_routes import listing_router
from .model_connection.discovery import build_discovery
from .model_connection.gateway import ModelGateway
from .model_connection.routes import agent_model_router
from .model_connection.sessions import ModelSessions

from .research_adapters import BriefInterpreter, DemoBriefInterpreter, FixtureCatalog, ResearchCatalog
from .research_routes import research_router
from .research_store import ResearchStore
from .review_agent import LocalReviewModel
from .scraping.admin_routes import scraping_admin_router
from .scraping.engine import DiscoveryCoordinator
from .scraping.http import ScrapingHttpClient
from .scraping.registry import ScrapingStore
from .scraping.routes import discovery_user_router

DEFAULT_DATABASE = Path(__file__).resolve().parents[1] / "data" / "decimate.sqlite3"


def create_app(
    database_path: Path = DEFAULT_DATABASE,
    interpreter: BriefInterpreter | None = None,
    catalog: ResearchCatalog | None = None,
    *,
    specialists: SpecialistAdapters | None = None,
    http_client_factory: Callable[[], ScrapingHttpClient] | None = None,
) -> FastAPI:
    store = ResearchStore(database_path)
    scraping_store = ScrapingStore(store.engine)
    accounts = LocalAccounts(database_path.with_suffix(".accounts.sqlite3"))
    models = ModelSessions()
    coordinator = DiscoveryCoordinator(
        store,
        scraping_store,
        gateway=ModelGateway(),
        http_client_factory=http_client_factory,
    )
    require_admin = make_admin_guard(accounts)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        store.start()
        scraping_store.start()
        try:
            accounts.start()
            yield
        finally:
            store.close()

    api = FastAPI(title="DeciMate API", version="0.1.0", lifespan=lifespan)
    api.add_middleware(ActivityMiddleware, database=accounts.database)
    discover_sources = build_discovery()
    api.include_router(local_account_router(accounts, models.disconnect_owner))
    api.include_router(listing_router(store.engine, accounts, models, scraping_store))
    api.include_router(
        admin_router(
            accounts,
            store,
            models.disconnect_owner,
            search_configured=discover_sources is not None,
            scraping_store=scraping_store,
            require_admin_dep=require_admin,
        )
    )
    api.include_router(scraping_admin_router(require_admin, scraping_store, coordinator))
    semantic_search = None
    if model_dir := environ.get("DECIMATE_EMBEDDING_DIR"):
        from .semantic_search import SemanticSearch
        semantic_search = SemanticSearch(Path(model_dir)).search
    review_model = None
    if review_url := environ.get("DECIMATE_REVIEW_BASE_URL"):
        review_model = LocalReviewModel(review_url, environ["DECIMATE_REVIEW_MODEL"])
    api.include_router(research_router(
        store, interpreter or DemoBriefInterpreter(), catalog or FixtureCatalog(), accounts, semantic_search, review_model,
        on_delete=lambda rid: (coordinator.cancel_discovery(rid), scraping_store.delete_research_data(rid)),
    ))
    api.include_router(discovery_user_router(store, accounts, coordinator, models=models))
    api.include_router(
        agent_model_router(
            store,
            accounts,
            sessions=models,
            specialists=specialists,
            discover_sources=discover_sources,
            coordinator=coordinator,
            semantic_search=semantic_search,
        )
    )

    @api.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return api


app = create_app(Path(environ.get("DECIMATE_DB_PATH", str(DEFAULT_DATABASE))))
