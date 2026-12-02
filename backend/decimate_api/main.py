from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from os import environ
from pathlib import Path

from fastapi import FastAPI

from .research_adapters import BriefInterpreter, DemoBriefInterpreter, FixtureCatalog, ResearchCatalog
from .research_routes import research_router
from .research_store import ResearchStore

DEFAULT_DATABASE = Path(__file__).resolve().parents[1] / "data" / "decimate.sqlite3"


def create_app(
    database_path: Path = DEFAULT_DATABASE,
    interpreter: BriefInterpreter | None = None,
    catalog: ResearchCatalog | None = None,
) -> FastAPI:
    store = ResearchStore(database_path)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        store.start()
        try:
            yield
        finally:
            store.close()

    api = FastAPI(title="DeciMate API", version="0.1.0", lifespan=lifespan)
    semantic_search = None
    if model_dir := environ.get("DECIMATE_EMBEDDING_DIR"):
        from .semantic_search import SemanticSearch
        semantic_search = SemanticSearch(Path(model_dir)).search
    api.include_router(research_router(
        store, interpreter or DemoBriefInterpreter(), catalog or FixtureCatalog(), semantic_search,
    ))

    @api.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return api


app = create_app(Path(environ.get("DECIMATE_DB_PATH", str(DEFAULT_DATABASE))))
