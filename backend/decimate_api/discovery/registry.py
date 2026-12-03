"""Source Registry: persistent website source catalog, default seeding, CRUD, and health tracking."""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import Settings
from ..db.models import Source, SourceRun, utcnow
from ..services.errors import DomainError
from .adapters import get_adapter

_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,38}$")

DEFAULT_SOURCES: list[dict[str, Any]] = [
    {
        "key": "akakce",
        "name": "Akakçe",
        "base_url": "https://www.akakce.com",
        "adapter": "akakce",
        "enabled": True,
        "is_default": True,
        "categories": ["tv", "laptop", "phone", "headphones", "*"],
        "config": {
            "min_interval": 3.0,
            "max_pages": 1,
            "detail_limit": 5,
            "category_paths": {
                "tv": "/televizyon.html",
                "laptop": "/laptop-notebook.html",
                "phone": "/cep-telefonu.html",
                "headphones": "/bluetooth-kulaklik.html",
            },
        },
        "notes": (
            "robots.txt allows category pages (/televizyon.html, etc.) and /arama/?q=, while disallowing filter query params "
            "(?s=, ?c=, ?f=, ?p1=, ?p2=, ?sayfa=). Polite rate-limited access with direct links back to product and retailer pages."
        ),
    },
    {
        "key": "cimri",
        "name": "Cimri",
        "base_url": "https://www.cimri.com",
        "adapter": "cimri",
        "enabled": True,
        "is_default": True,
        "categories": ["tv", "laptop", "phone", "headphones"],
        "config": {
            "min_interval": 3.5,
            "max_pages": 1,
            "detail_limit": 4,
            "category_paths": {
                "tv": "/televizyon",
                "laptop": "/dizustu-bilgisayar",
                "phone": "/cep-telefonlari",
                "headphones": "/kulaklik",
            },
        },
        "notes": (
            "robots.txt disallows /arama, filter params, and /api/. Category paths are permitted by robots.txt but live "
            "automated requests currently encounter an anti-bot security verification page (HTTP 403), which is reported honestly without bypass."
        ),
    },
    {
        "key": "amazon_tr",
        "name": "Amazon Türkiye",
        "base_url": "https://www.amazon.com.tr",
        "adapter": "amazon_tr",
        "enabled": True,
        "is_default": True,
        "categories": ["tv", "laptop", "phone", "headphones", "*"],
        "config": {
            "marketplace": "www.amazon.com.tr",
            "max_queries": 2,
        },
        "notes": (
            "Uses official Amazon Creators API v1 (OAuth 2.0 client_credentials + catalog/v1/searchItems); does not scrape Amazon HTML. "
            "Requires DECIMATE_AMAZON_CREATORS_CREDENTIAL_ID, DECIMATE_AMAZON_CREATORS_CREDENTIAL_SECRET, and DECIMATE_AMAZON_PARTNER_TAG."
        ),
    },
]


def ensure_default_sources(db: Session, now: datetime | None = None) -> list[Source]:
    """Idempotently seed Akakce, Cimri, and Amazon Türkiye if not yet present."""
    ts = now or utcnow()
    existing = {s.key: s for s in db.scalars(select(Source))}
    created: list[Source] = []
    for spec in DEFAULT_SOURCES:
        if spec["key"] in existing:
            continue
        row = Source(
            key=spec["key"],
            name=spec["name"],
            base_url=spec["base_url"],
            adapter=spec["adapter"],
            enabled=spec["enabled"],
            categories=list(spec["categories"]),
            config=dict(spec["config"]),
            notes=spec["notes"],
            is_default=spec["is_default"],
            status="unknown",
            created_at=ts,
            updated_at=ts,
        )
        db.add(row)
        created.append(row)
    if created:
        db.flush()
    return list(db.scalars(select(Source).order_by(Source.is_default.desc(), Source.created_at)))


def has_enabled_sources(db: Session) -> bool:
    return db.scalar(select(Source.id).where(Source.enabled.is_(True)).limit(1)) is not None


def list_sources(db: Session) -> list[Source]:
    return list(db.scalars(select(Source).order_by(Source.is_default.desc(), Source.created_at)))


def get_source(db: Session, source_id: str) -> Source | None:
    return db.get(Source, source_id)


def get_source_by_key(db: Session, key: str) -> Source | None:
    return db.scalar(select(Source).where(Source.key == key))


def _validate_base_url(base_url: str) -> str:
    clean = base_url.strip().rstrip("/")
    parsed = urlparse(clean)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise DomainError("base_url must be a valid http or https URL.", 422, "invalid_url")
    return clean


def _validate_adapter(adapter_name: str) -> str:
    clean = adapter_name.strip()
    if get_adapter(clean) is None:
        raise DomainError(f"Unknown adapter '{clean}'.", 422, "unknown_adapter")
    return clean


def create_source(
    db: Session,
    *,
    key: str,
    name: str,
    base_url: str,
    adapter: str = "generic_structured",
    enabled: bool = False,
    categories: list[str] | None = None,
    config: dict[str, Any] | None = None,
    notes: str = "",
    now: datetime | None = None,
) -> Source:
    ts = now or utcnow()
    clean_key = key.strip().lower()
    if not _KEY_RE.match(clean_key):
        raise DomainError("Source key must match ^[a-z0-9][a-z0-9_-]{1,38}$.", 422, "invalid_source_key")
    if get_source_by_key(db, clean_key) is not None:
        raise DomainError(f"A source with key '{clean_key}' already exists.", 409, "duplicate_source_key")
    clean_name = name.strip()
    if not clean_name:
        raise DomainError("Source name is required.", 422, "invalid_name")
    clean_url = _validate_base_url(base_url)
    clean_adapter = _validate_adapter(adapter)
    row = Source(
        key=clean_key,
        name=clean_name,
        base_url=clean_url,
        adapter=clean_adapter,
        enabled=bool(enabled),
        categories=[c.strip().lower() for c in (categories or ["*"]) if c.strip()] or ["*"],
        config=dict(config or {}),
        notes=notes.strip(),
        is_default=False,
        status="unknown",
        created_at=ts,
        updated_at=ts,
    )
    db.add(row)
    db.flush()
    return row


def update_source(db: Session, source: Source, patch: dict[str, Any], now: datetime | None = None) -> Source:
    ts = now or utcnow()
    if "name" in patch and patch["name"] is not None:
        clean = str(patch["name"]).strip()
        if not clean:
            raise DomainError("Source name cannot be empty.", 422, "invalid_name")
        source.name = clean
    if "base_url" in patch and patch["base_url"] is not None:
        source.base_url = _validate_base_url(str(patch["base_url"]))
    if "adapter" in patch and patch["adapter"] is not None:
        source.adapter = _validate_adapter(str(patch["adapter"]))
    if "enabled" in patch and patch["enabled"] is not None:
        source.enabled = bool(patch["enabled"])
    if "categories" in patch and patch["categories"] is not None:
        source.categories = [str(c).strip().lower() for c in patch["categories"] if str(c).strip()] or ["*"]
    if "config" in patch and patch["config"] is not None:
        if not isinstance(patch["config"], dict):
            raise DomainError("config must be a JSON object.", 422, "invalid_config")
        source.config = dict(patch["config"])
    if "notes" in patch and patch["notes"] is not None:
        source.notes = str(patch["notes"]).strip()
    if patch.get("clear_cooldown"):
        source.blocked_until = None
        if source.status == "blocked":
            source.status = "unknown"
            source.status_detail = "Cooldown cleared by administrator."
    source.updated_at = ts
    db.flush()
    return source


def delete_source(db: Session, source: Source) -> None:
    if source.is_default:
        raise DomainError("Default sources cannot be deleted; disable the source instead.", 409, "cannot_delete_default_source")
    for run in list(db.scalars(select(SourceRun).where(SourceRun.source_id == source.id))):
        db.delete(run)
    db.flush()
    db.delete(source)
    db.flush()


def source_dict(source: Source, settings: Settings, now: datetime | None = None) -> dict[str, Any]:
    ts = now or utcnow()
    adapter = get_adapter(source.adapter)
    creds_ok, creds_msg = adapter.credentials_status(settings, source) if adapter else (False, f"Adapter '{source.adapter}' missing")
    in_cooldown = bool(source.blocked_until and source.blocked_until > ts)
    return {
        "id": source.id,
        "key": source.key,
        "name": source.name,
        "base_url": source.base_url,
        "adapter": source.adapter,
        "enabled": source.enabled,
        "categories": source.categories or [],
        "config": source.config or {},
        "notes": source.notes or "",
        "is_default": source.is_default,
        "status": source.status if creds_ok or source.status == "blocked" else "credentials_missing",
        "status_detail": source.status_detail or (None if creds_ok else creds_msg),
        "credentials_configured": creds_ok,
        "in_cooldown": in_cooldown,
        "blocked_until": source.blocked_until,
        "last_success_at": source.last_success_at,
        "last_attempt_at": source.last_attempt_at,
        "last_error": source.last_error,
        "consecutive_failures": source.consecutive_failures,
        "last_test_at": source.last_test_at,
        "last_test_ok": source.last_test_ok,
        "last_test_report": source.last_test_report or {},
        "adapter_meta": adapter.meta.model_dump(mode="json") if adapter else None,
        "created_at": source.created_at,
        "updated_at": source.updated_at,
    }


def record_source_outcome(
    db: Session,
    source: Source,
    *,
    status: str,
    method: str | None,
    requests_made: int,
    listings_found: int,
    products_extracted: int,
    error: str | None,
    detail: dict[str, Any] | None,
    now: datetime,
    cooldown_minutes: int,
    research_id: str | None = None,
    run_id: str | None = None,
    purpose: str = "research",
) -> SourceRun:
    run = SourceRun(
        source_id=source.id,
        research_id=research_id,
        run_id=run_id,
        purpose=purpose,
        status=status,
        method=method,
        requests_made=requests_made,
        listings_found=listings_found,
        products_extracted=products_extracted,
        error=error[:1000] if error else None,
        detail=detail or {},
        started_at=now,
        finished_at=now,
    )
    db.add(run)
    source.last_attempt_at = now
    if status in ("ok", "partial"):
        source.status = "ok"
        source.status_detail = detail.get("summary") if isinstance(detail, dict) else None
        source.last_success_at = now
        source.last_error = None
        source.consecutive_failures = 0
        source.blocked_until = None
    elif status == "blocked":
        source.status = "blocked"
        source.status_detail = error
        source.last_error = error
        source.consecutive_failures += 1
        source.blocked_until = now + timedelta(minutes=cooldown_minutes)
    else:
        source.status = status
        source.status_detail = error
        source.last_error = error
        source.consecutive_failures += 1
    source.updated_at = now
    db.flush()
    return run
