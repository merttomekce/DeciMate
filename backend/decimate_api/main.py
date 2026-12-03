from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from os import environ
from pathlib import Path

from fastapi import FastAPI

from .activity import ActivityMiddleware
from .admin import admin_router
from .agents.contracts import SpecialistAdapters
from .local_accounts import LocalAccounts, local_account_router
from .model_connection.discovery import build_discovery
from .model_connection.routes import agent_model_router
from .model_connection.sessions import ModelSessions

from .research_adapters import BriefInterpreter, DemoBriefInterpreter, FixtureCatalog, ResearchCatalog
from .research_routes import research_router
from .research_store import ResearchStore

DEFAULT_DATABASE = Path(__file__).resolve().parents[1] / "data" / "decimate.sqlite3"


def create_app(
    database_path: Path = DEFAULT_DATABASE,
    interpreter: BriefInterpreter | None = None,
    catalog: ResearchCatalog | None = None,
    *,
    specialists: SpecialistAdapters | None = None,
) -> FastAPI:
    store = ResearchStore(database_path)
    accounts = LocalAccounts(database_path.with_suffix(".accounts.sqlite3"))
    models = ModelSessions()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        store.start()
        try:
            accounts.start()
            yield
        finally:
            store.close()

    api = FastAPI(title="DeciMate API", version="0.1.0", lifespan=lifespan)
    api.add_middleware(ActivityMiddleware, database=accounts.database)
    discover_sources = build_discovery()
    api.include_router(local_account_router(accounts, models.disconnect_owner))
    api.include_router(admin_router(accounts, store, models.disconnect_owner, search_configured=discover_sources is not None))
    api.include_router(research_router(store, interpreter or DemoBriefInterpreter(), catalog or FixtureCatalog(), accounts))
    api.include_router(agent_model_router(
        store, accounts, sessions=models, specialists=specialists, discover_sources=discover_sources,
    ))

    @api.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return api


app = create_app(Path(environ.get("DECIMATE_DB_PATH", str(DEFAULT_DATABASE))))
