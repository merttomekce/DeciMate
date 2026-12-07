"""Admin Web Scraping Management & Agent Execution Monitoring endpoints.

Reuses existing admin authentication (``require_admin`` dependency from ``admin.py``).
"""

from __future__ import annotations

import re
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from .adapters import list_adapters
from .engine import DiscoveryCoordinator
from .registry import ScrapingStore


class SourceCreateIn(BaseModel):
    key: str | None = Field(default=None, min_length=2, max_length=40)
    name: str = Field(min_length=1, max_length=120)
    base_url: str = Field(min_length=8, max_length=300)
    adapter: str = "generic"
    scraping_strategy: Literal["general", "site_specific", "official_api"] | None = None
    enabled: bool = False
    categories: list[str] = Field(default_factory=lambda: ["*"])
    config: dict[str, Any] = Field(default_factory=dict)
    notes: str = ""


class SourceUpdateIn(BaseModel):
    name: str | None = None
    base_url: str | None = None
    adapter: str | None = None
    scraping_strategy: Literal["general", "site_specific", "official_api"] | None = None
    enabled: bool | None = None
    categories: list[str] | None = None
    config: dict[str, Any] | None = None
    notes: str | None = None
    clear_cooldown: bool = False


class SourceTestIn(BaseModel):
    category: str = "television"
    query: str | None = None


def scraping_admin_router(
    require_admin: Any,
    scraping_store: ScrapingStore,
    coordinator: DiscoveryCoordinator,
) -> APIRouter:
    router = APIRouter(
        prefix="/api/admin/scraping",
        tags=["admin web scraping"],
        dependencies=[Depends(require_admin)],
    )

    @router.get("/sources")
    def list_sources() -> dict[str, Any]:
        return {
            "sources": [s.model_dump(mode="json") for s in scraping_store.list_sources()],
            "adapters": [a.model_dump(mode="json") for a in list_adapters()],
        }

    @router.post("/sources", status_code=201)
    def create_source(body: SourceCreateIn) -> dict[str, Any]:
        slug = body.key or re.sub(r"[^a-z0-9_-]+", "_", body.name.strip().lower()).strip("_-")
        if len(slug) < 2:
            slug = f"src_{slug}"
        try:
            created = scraping_store.create_source(
                key=slug,
                name=body.name,
                base_url=body.base_url,
                adapter=body.adapter,
                scraping_strategy=body.scraping_strategy,
                enabled=body.enabled,
                categories=body.categories,
                config=body.config,
                notes=body.notes,
            )
            return created.model_dump(mode="json")
        except KeyError as exc:
            raise HTTPException(409, str(exc)) from None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    @router.patch("/sources/{source_id}")
    def update_source(source_id: str, body: SourceUpdateIn) -> dict[str, Any]:
        try:
            updated = scraping_store.update_source(source_id, body.model_dump(exclude_unset=True))
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        if updated is None:
            raise HTTPException(404, "Website source not found.")
        return updated.model_dump(mode="json")

    @router.post("/sources/{source_id}/test")
    async def test_source(source_id: str, body: SourceTestIn | None = None) -> dict[str, Any]:
        payload = body or SourceTestIn()
        try:
            return await coordinator.test_source_availability(source_id, category=payload.category, query=payload.query)
        except KeyError:
            raise HTTPException(404, "Website source not found.") from None

    @router.get("/executions")
    def list_executions(
        research_id: str | None = None,
        source_id: str | None = None,
        limit: int = Query(default=40, ge=1, le=200),
    ) -> dict[str, Any]:
        return {
            "jobs": scraping_store.list_jobs(research_id=research_id, limit=min(limit, 50)),
            "runs": scraping_store.list_runs(research_id=research_id, source_id=source_id, limit=limit),
        }

    @router.get("/executions/{run_id}")
    def get_execution_detail(run_id: str) -> dict[str, Any]:
        run = scraping_store.get_run(run_id)
        if run is None:
            raise HTTPException(404, "Scraping execution record not found.")
        return run

    @router.get("/agent-events")
    def list_agent_events(
        research_id: str | None = None,
        job_id: str | None = None,
        limit: int = Query(default=60, ge=1, le=200),
    ) -> dict[str, Any]:
        return {"events": scraping_store.list_agent_events(research_id=research_id, job_id=job_id, limit=limit)}

    return router
