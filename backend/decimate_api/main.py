from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .api import routes_admin, routes_candidates, routes_llm, routes_research, routes_sessions
from .config import Settings, get_settings
from .services.errors import DomainError
from .services.runs import AppServices, build_services


def create_app(settings: Settings | None = None, services: AppServices | None = None) -> FastAPI:
    cfg = settings or get_settings()
    svc = services or build_services(cfg)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        yield
        for rid in list(svc.runs._tasks):
            svc.runs.cancel(rid)

    application = FastAPI(
        title="DeciMate API",
        version="0.2.0",
        description=(
            "Backend-first API for AI-assisted product research, evidence provenance, "
            "deterministic constraint evaluation, and reversible decision maps."
        ),
        lifespan=lifespan,
    )
    application.state.services = svc
    application.state.settings = cfg

    application.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.exception_handler(DomainError)
    async def handle_domain_error(_: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": exc.code, "message": exc.message, "details": exc.details}},
        )

    @application.get("/api/health", tags=["health"])
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @application.get("/api/v1/health", tags=["health"])
    async def health_v1() -> dict[str, object]:
        return {
            "status": "ok",
            "version": "0.2.0",
            "search_provider": cfg.search_provider,
            "rag_enabled": cfg.rag_enabled,
        }

    application.include_router(routes_llm.router)
    application.include_router(routes_sessions.router)
    application.include_router(routes_research.router)
    application.include_router(routes_candidates.router)
    application.include_router(routes_admin.router)

    return application


app = create_app()
