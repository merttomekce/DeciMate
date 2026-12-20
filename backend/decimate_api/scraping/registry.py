"""Persistent Source Registry and Scraping/Agent Execution Store (shared SQLite DB via SQLAlchemy)."""

from __future__ import annotations

import ipaddress
import re
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import JSON, Boolean, DateTime, Engine, Integer, String, Text, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from ..research_models import new_id, now as utcnow
from .adapters import get_adapter
from .adapters.base import SourceConfigRecord

_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,38}$")


class ScrapingBase(DeclarativeBase):
    pass


class SourceRow(ScrapingBase):
    __tablename__ = "sources"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    key: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    base_url: Mapped[str] = mapped_column(String(300))
    adapter: Mapped[str] = mapped_column(String(40))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    categories: Mapped[list] = mapped_column(JSON, default=list)
    access_method: Mapped[str] = mapped_column(String(32), default="structured_html")
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    notes: Mapped[str] = mapped_column(Text, default="")
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    availability: Mapped[str] = mapped_column(String(32), default="untested")
    availability_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    blocked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0)
    last_test_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_test_ok: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    last_test_report: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ScrapeJobRow(ScrapingBase):
    __tablename__ = "scrape_jobs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    research_id: Mapped[str] = mapped_column(String(64), index=True)
    category: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(24), default="running")  # running | completed | failed
    progress_message: Mapped[str] = mapped_column(Text, default="")
    queries: Mapped[list] = mapped_column(JSON, default=list)
    sources_planned: Mapped[list] = mapped_column(JSON, default=list)
    sources_skipped: Mapped[list] = mapped_column(JSON, default=list)
    candidates_created: Mapped[int] = mapped_column(Integer, default=0)
    candidates_updated: Mapped[int] = mapped_column(Integer, default=0)
    conflicts_flagged: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ScrapeRunRow(ScrapingBase):
    __tablename__ = "scrape_runs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    job_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    research_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    source_id: Mapped[str] = mapped_column(String(32), index=True)
    source_key: Mapped[str] = mapped_column(String(40))
    purpose: Mapped[str] = mapped_column(String(16), default="research")  # research | test | recheck
    status: Mapped[str] = mapped_column(String(32), default="running")
    method: Mapped[str | None] = mapped_column(String(32), nullable=True)
    requests_made: Mapped[int] = mapped_column(Integer, default=0)
    products_discovered: Mapped[int] = mapped_column(Integer, default=0)
    products_extracted: Mapped[int] = mapped_column(Integer, default=0)
    extraction_failures: Mapped[int] = mapped_column(Integer, default=0)
    validation_summary: Mapped[dict] = mapped_column(JSON, default=dict)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AgentEventRow(ScrapingBase):
    """Structured workflow execution record for Admin monitoring (no chain-of-thought or user chat text)."""

    __tablename__ = "agent_events"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    job_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    research_id: Mapped[str] = mapped_column(String(64), index=True)
    seq: Mapped[int] = mapped_column(Integer, default=1)
    step: Mapped[str] = mapped_column(String(60))
    agent_name: Mapped[str] = mapped_column(String(60))
    parent_step: Mapped[str | None] = mapped_column(String(60), nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="running")  # running | completed | failed | skipped
    input_data: Mapped[dict] = mapped_column(JSON, default=dict)
    output_data: Mapped[dict] = mapped_column(JSON, default=dict)
    tools_called: Mapped[list] = mapped_column(JSON, default=list)
    sources_retrieved: Mapped[list] = mapped_column(JSON, default=list)
    validation: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)


DEFAULT_SOURCES: list[dict[str, Any]] = [
    {
        "key": "akakce",
        "name": "Akakçe",
        "base_url": "https://www.akakce.com",
        "adapter": "akakce",
        "enabled": True,
        "is_default": True,
        "categories": ["*"],
        "access_method": "structured_html",
        "config": {
            "min_interval": 3.0,
            "max_pages": 2,
            "max_products": 12,
            "detail_limit": 8,
            "category_paths": {
                "television": "/televizyon.html",
                "laptop": "/laptop-notebook.html",
                "smartphone": "/cep-telefonu.html",
                "headphones": "/bluetooth-kulaklik.html",
                "monitor": "/monitor.html",
            },
        },
        "notes": (
            "robots.txt allows category pages (/televizyon.html etc.) and /arama/?q=, while disallowing filter params "
            "(?s=, ?c=, ?f=, ?p1=, ?p2=, ?sayfa=). Polite rate-limited requests with original retailer/product links."
        ),
    },
    {
        "key": "fiyatgetir",
        "name": "Fiyatgetir",
        "base_url": "https://fiyatgetir.com",
        "adapter": "fiyatgetir",
        "enabled": True,
        "is_default": True,
        "categories": ["*"],
        "access_method": "structured_html",
        "config": {
            "min_interval": 2.0,
            "max_pages": 2,
            "max_products": 12,
            "detail_limit": 5,
        },
        "notes": (
            "robots.txt permits /Default/SearchSuggest, /products/<slug> (and ?page=2), and /p/<slug> detail pages "
            "while disallowing /Search, /Redirect/, /api/, and filter params. Outbound /Redirect/Market offer links "
            "are surfaced to users without being fetched by the crawler."
        ),
    },
    {
        "key": "cimri",
        "name": "Cimri",
        "base_url": "https://www.cimri.com",
        "adapter": "cimri",
        "enabled": True,
        "is_default": True,
        "categories": ["*"],
        "access_method": "structured_html",
        "config": {
            "min_interval": 3.5,
            "max_pages": 1,
            "detail_limit": 4,
            "category_paths": {
                "television": "/televizyon",
                "laptop": "/dizustu-bilgisayar",
                "smartphone": "/cep-telefonlari",
                "headphones": "/kulaklik",
                "monitor": "/monitor",
                "keyboard": "/klavye",
                "mechanical keyboard": "/klavye",
                "gaming keyboard": "/oyuncu-klavyesi",
                "mouse": "/mouse",
                "foundation": "/fondoten",
                "mascara": "/maskara",
                "lipstick": "/ruj",
                "concealer": "/kapatici",
                "blush": "/allik",
                "powder": "/pudra",
                "skincare": "/cilt-bakimi",
                "perfume": "/parfum",
            },
        },
        "notes": (
            "robots.txt disallows /arama, filter params, and /api/. Only category paths are configured; "
            "Cloudflare security challenges (HTTP 403) are reported honestly without bypass."
        ),
    },
    {
        "key": "amazon_tr",
        "name": "Amazon Türkiye",
        "base_url": "https://www.amazon.com.tr",
        "adapter": "amazon_tr",
        "enabled": True,
        "is_default": True,
        "categories": ["*"],
        "access_method": "structured_html",
        "config": {"marketplace": "www.amazon.com.tr", "max_queries": 1, "min_interval": 3.5, "detail_limit": 3},
        "notes": (
            "Uses official Amazon Creators API v1 when credentials are configured "
            "(DECIMATE_AMAZON_CREATORS_CREDENTIAL_ID/SECRET and DECIMATE_AMAZON_PARTNER_TAG), "
            "otherwise uses robots-permitted public HTML search (/s?k=), dynamic #s-refinements filters, and /dp/<ASIN> detail specs."
        ),
    },
    {
        "key": "gratis",
        "name": "Gratis Türkiye",
        "base_url": "https://www.gratis.com",
        "adapter": "gratis",
        "enabled": True,
        "is_default": True,
        "categories": ["*"],
        "access_method": "structured_html",
        "config": {"min_interval": 2.5, "max_pages": 2, "max_products": 12, "detail_limit": 5},
        "notes": (
            "robots.txt disallows /search and filter query params (?query=, ?brand=, ?priceRange=, ?finish=). "
            "Uses permitted category pages (...-c-<id>) and Product JSON-LD detail pages (...-p-<id>)."
        ),
    },
    {
        "key": "rossmann_tr",
        "name": "Rossmann Türkiye",
        "base_url": "https://www.rossmann.com.tr",
        "adapter": "rossmann_tr",
        "enabled": True,
        "is_default": True,
        "categories": ["*"],
        "access_method": "structured_html",
        "config": {"min_interval": 2.5, "max_pages": 1, "detail_limit": 5},
        "notes": (
            "robots.txt disallows /catalogsearch/result/*, ?categoryId=, and ?dir=. "
            "Uses permitted category paths, dynamic ?filters[...]= facets (with dir/categoryId stripped), and Product JSON-LD detail pages."
        ),
    },
    {
        "key": "sephora_tr",
        "name": "Sephora Türkiye",
        "base_url": "https://www.sephora.com.tr",
        "adapter": "sephora_tr",
        "enabled": True,
        "is_default": True,
        "categories": ["*"],
        "access_method": "structured_html",
        "config": {"min_interval": 3.5, "detail_limit": 4},
        "notes": (
            "Site-specific SFCC cosmetics adapter with shade swatch extraction. Live automated HTTP requests "
            "are currently blocked by Akamai Bot Manager (HTTP 403) and reported honestly as Access restricted without bypass."
        ),
    },
    {
        "key": "eveshop_tr",
        "name": "Eve Shop",
        "base_url": "https://www.eveshop.com.tr",
        "adapter": "eveshop_tr",
        "enabled": True,
        "is_default": True,
        "categories": ["*"],
        "access_method": "structured_html",
        "config": {"min_interval": 4.0, "max_queries": 1, "limit": 10},
        "notes": (
            "Uses Shopify's robots-permitted predictive search JSON endpoint (/search/suggest.json?q=...&resources[type]=product) "
            "with polite spacing (4s) to retrieve structured cosmetics listings and avoid HTML burst 429 limits."
        ),
    },
]


def validate_source_base_url(base_url: str) -> str:
    clean = base_url.strip().rstrip("/")
    parsed = urlparse(clean)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https") or not host or "." not in host:
        raise ValueError("Use a valid public http or https URL with a domain name.")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Source URLs must not include credentials.")
    if host in ("localhost", "localhost.localdomain") or host.endswith((".local", ".internal", ".localhost")):
        raise ValueError("Local or internal hostnames are not permitted for website sources.")
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            raise ValueError("Private or reserved IP addresses are not permitted for website sources.")
    except ValueError as exc:
        if "not permitted" in str(exc):
            raise
    return clean


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _to_record(row: SourceRow) -> SourceConfigRecord:
    return SourceConfigRecord(
        id=row.id,
        key=row.key,
        name=row.name,
        base_url=row.base_url,
        adapter=row.adapter,
        enabled=row.enabled,
        categories=list(row.categories or []),
        access_method=row.access_method,
        config=dict(row.config or {}),
        notes=row.notes or "",
        is_default=row.is_default,
        availability=row.availability,
        availability_detail=row.availability_detail,
        blocked_until=_aware(row.blocked_until),
        last_success_at=_aware(row.last_success_at),
        last_attempt_at=_aware(row.last_attempt_at),
        last_error=row.last_error,
        consecutive_failures=row.consecutive_failures,
        last_test_at=_aware(row.last_test_at),
        last_test_ok=row.last_test_ok,
        last_test_report=dict(row.last_test_report or {}),
    )


_REMOVED_SOURCE_KEYS = {"watsons_tr"}


class ScrapingStore:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def start(self) -> None:
        with self.engine.begin() as connection:
            ScrapingBase.metadata.create_all(connection)
        with Session(self.engine) as db:
            self.ensure_default_sources(db)
            legacy = db.scalar(select(SourceRow).where(SourceRow.key == "sikayetvar"))
            if legacy is not None:
                legacy.enabled = False
                legacy.is_default = False
            removed_watsons = db.scalar(select(SourceRow).where(SourceRow.key == "watsons_tr"))
            if removed_watsons is not None:
                removed_watsons.enabled = False
                removed_watsons.is_default = False
                removed_watsons.notes = "Removed from active integration scope."
            db.commit()

    def ensure_default_sources(self, db: Session) -> list[SourceConfigRecord]:
        ts = utcnow()
        existing = {s.key: s for s in db.scalars(select(SourceRow))}
        legacy_cats = {"television", "laptop", "smartphone", "headphones", "monitor", "other"}
        for spec in DEFAULT_SOURCES:
            if spec["key"] in existing:
                row = existing[spec["key"]]
                # Repair built-in default sources whose adapter drifted to "generic" or legacy config.
                if row.is_default and row.adapter != spec["adapter"]:
                    row.adapter = spec["adapter"]
                    row.access_method = spec["access_method"]
                    row.availability = "untested"
                    row.availability_detail = "Adapter restored to dedicated site-specific scraper."
                    row.last_error = None
                    row.blocked_until = None
                    row.consecutive_failures = 0
                    row.updated_at = ts
                # Idempotently widen legacy default 5-category lists to ["*"] without overwriting custom edits.
                cur_cats = set(row.categories or [])
                if row.is_default and cur_cats and cur_cats.issubset(legacy_cats) and "*" in spec["categories"]:
                    row.categories = ["*"]
                    row.updated_at = ts
                if row.is_default and row.key == "amazon_tr" and row.access_method == "official_api":
                    row.access_method = "structured_html"
                    row.updated_at = ts
                continue
            db.add(
                SourceRow(
                    id=new_id(),
                    key=spec["key"],
                    name=spec["name"],
                    base_url=spec["base_url"],
                    adapter=spec["adapter"],
                    enabled=spec["enabled"],
                    categories=list(spec["categories"]),
                    access_method=spec["access_method"],
                    config=dict(spec["config"]),
                    notes=spec["notes"],
                    is_default=spec["is_default"],
                    availability="untested",
                    created_at=ts,
                    updated_at=ts,
                )
            )
        db.flush()
        return [
            _to_record(r)
            for r in db.scalars(select(SourceRow).order_by(SourceRow.is_default.desc(), SourceRow.created_at))
            if r.key not in _REMOVED_SOURCE_KEYS
        ]

    def list_sources(self, *, include_removed: bool = False) -> list[SourceConfigRecord]:
        with Session(self.engine) as db:
            rows = self.ensure_default_sources(db)
            if include_removed:
                rows = [
                    _to_record(r)
                    for r in db.scalars(select(SourceRow).order_by(SourceRow.is_default.desc(), SourceRow.created_at))
                ]
            db.commit()
            return rows

    def has_enabled_sources(self) -> bool:
        with Session(self.engine) as db:
            return db.scalar(
                select(SourceRow.id)
                .where(SourceRow.enabled.is_(True), SourceRow.key.notin_(_REMOVED_SOURCE_KEYS))
                .limit(1)
            ) is not None

    def get_source(self, source_id: str) -> SourceConfigRecord | None:
        with Session(self.engine) as db:
            row = db.get(SourceRow, source_id)
            return _to_record(row) if row else None

    def create_source(
        self,
        *,
        key: str,
        name: str,
        base_url: str,
        adapter: str,
        enabled: bool,
        categories: list[str],
        config: dict[str, Any],
        notes: str,
    ) -> SourceConfigRecord:
        clean_key = key.strip().lower()
        if not _KEY_RE.match(clean_key):
            raise ValueError("Source key must be 2–39 lowercase alphanumeric characters, hyphens, or underscores.")
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Source name is required.")
        clean_url = validate_source_base_url(base_url)
        adp = get_adapter(adapter.strip())
        if adp is None:
            raise ValueError(f"Unknown adapter '{adapter}'.")
        ts = utcnow()
        with Session(self.engine) as db:
            if db.scalar(select(SourceRow).where(SourceRow.key == clean_key)) is not None:
                raise KeyError(f"Source key '{clean_key}' already exists.")
            row = SourceRow(
                id=new_id(),
                key=clean_key,
                name=clean_name,
                base_url=clean_url,
                adapter=adp.meta.key,
                enabled=bool(enabled),
                categories=[c.strip().lower() for c in categories if c.strip()] or ["other"],
                access_method=adp.meta.access_method,
                config=dict(config or {}),
                notes=notes.strip(),
                is_default=False,
                availability="untested",
                created_at=ts,
                updated_at=ts,
            )
            db.add(row)
            db.commit()
            return _to_record(row)

    def update_source(self, source_id: str, patch: dict[str, Any]) -> SourceConfigRecord | None:
        ts = utcnow()
        with Session(self.engine) as db:
            row = db.get(SourceRow, source_id)
            if row is None:
                return None
            if "name" in patch and patch["name"] is not None:
                clean = str(patch["name"]).strip()
                if not clean:
                    raise ValueError("Source name cannot be empty.")
                row.name = clean
            if "base_url" in patch and patch["base_url"] is not None:
                row.base_url = validate_source_base_url(str(patch["base_url"]))
            if "adapter" in patch and patch["adapter"] is not None:
                adp = get_adapter(str(patch["adapter"]).strip())
                if adp is None:
                    raise ValueError(f"Unknown adapter '{patch['adapter']}'.")
                row.adapter = adp.meta.key
                row.access_method = adp.meta.access_method
            if "enabled" in patch and patch["enabled"] is not None:
                row.enabled = bool(patch["enabled"])
            if "categories" in patch and patch["categories"] is not None:
                row.categories = [str(c).strip().lower() for c in patch["categories"] if str(c).strip()] or ["other"]
            if "config" in patch and patch["config"] is not None:
                if not isinstance(patch["config"], dict):
                    raise ValueError("config must be a JSON object.")
                row.config = dict(patch["config"])
            if "notes" in patch and patch["notes"] is not None:
                row.notes = str(patch["notes"]).strip()
            if patch.get("clear_cooldown"):
                row.blocked_until = None
                if row.availability in ("restricted", "temporarily_unavailable"):
                    row.availability = "untested"
                    row.availability_detail = "Cooldown cleared by administrator."
            row.updated_at = ts
            db.commit()
            return _to_record(row)

    def record_source_run(
        self,
        source_id: str,
        *,
        job_id: str | None,
        research_id: str | None,
        purpose: str,
        status: str,
        method: str | None,
        requests_made: int,
        products_discovered: int,
        products_extracted: int,
        extraction_failures: int,
        validation_summary: dict[str, Any],
        detail: dict[str, Any],
        error: str | None,
        cooldown_minutes: int = 60,
        started_at: datetime | None = None,
        finished_at: datetime | None = None,
    ) -> str:
        t0 = started_at or utcnow()
        t1 = finished_at or utcnow()
        run_id = new_id()
        with Session(self.engine) as db:
            src = db.get(SourceRow, source_id)
            key = src.key if src else source_id
            db.add(
                ScrapeRunRow(
                    id=run_id,
                    job_id=job_id,
                    research_id=research_id,
                    source_id=source_id,
                    source_key=key,
                    purpose=purpose,
                    status=status,
                    method=method,
                    requests_made=requests_made,
                    products_discovered=products_discovered,
                    products_extracted=products_extracted,
                    extraction_failures=extraction_failures,
                    validation_summary=validation_summary,
                    detail=detail,
                    error=error[:1000] if error else None,
                    started_at=t0,
                    finished_at=t1,
                )
            )
            if src is not None:
                src.last_attempt_at = t1
                if purpose == "test":
                    src.last_test_at = t1
                    src.last_test_ok = status in ("operational", "ok")
                    src.last_test_report = detail
                if status in ("operational", "ok") and products_extracted > 0:
                    src.availability = "operational"
                    src.availability_detail = f"Last {purpose}: {products_extracted} product(s) extracted."
                    src.last_success_at = t1
                    src.last_error = None
                    src.consecutive_failures = 0
                    src.blocked_until = None
                elif status == "partial" and products_extracted > 0:
                    src.availability = "operational"
                    src.availability_detail = error or f"Partial: {products_extracted} product(s)."
                    src.last_success_at = t1
                    src.last_error = error
                elif status in ("restricted", "blocked"):
                    src.availability = "restricted"
                    src.availability_detail = error
                    src.last_error = error
                    src.consecutive_failures += 1
                    src.blocked_until = t1 + timedelta(minutes=cooldown_minutes)
                elif status == "temporarily_unavailable":
                    src.availability = "temporarily_unavailable"
                    src.availability_detail = error
                    src.last_error = error
                    src.consecutive_failures += 1
                    src.blocked_until = t1 + timedelta(minutes=min(cooldown_minutes, 15))
                elif status == "robots_blocked":
                    src.availability = "robots_blocked"
                    src.availability_detail = error
                    src.last_error = error
                    src.consecutive_failures += 1
                elif status in ("credentials_required", "credentials_missing"):
                    src.availability = "credentials_required"
                    src.availability_detail = error
                    src.last_error = error
                else:
                    src.availability = "error"
                    src.availability_detail = error
                    src.last_error = error
                    src.consecutive_failures += 1
                src.updated_at = t1
            db.commit()
        return run_id

    # --- Jobs & Agent Events -----------------------------------------------------------

    def create_job(self, research_id: str, category: str) -> str:
        jid = new_id()
        with Session(self.engine) as db:
            db.add(
                ScrapeJobRow(
                    id=jid,
                    research_id=research_id,
                    category=category,
                    status="running",
                    progress_message="Planning product discovery...",
                    started_at=utcnow(),
                )
            )
            db.commit()
        return jid

    def update_job(self, job_id: str, **fields: Any) -> None:
        with Session(self.engine) as db:
            row = db.get(ScrapeJobRow, job_id)
            if row is None:
                return
            for k, v in fields.items():
                if hasattr(row, k):
                    setattr(row, k, v)
            db.commit()

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with Session(self.engine) as db:
            row = db.get(ScrapeJobRow, job_id)
            return self._job_dict(row) if row else None

    def latest_job_for_research(self, research_id: str) -> dict[str, Any] | None:
        with Session(self.engine) as db:
            row = db.scalar(select(ScrapeJobRow).where(ScrapeJobRow.research_id == research_id).order_by(ScrapeJobRow.started_at.desc()).limit(1))
            return self._job_dict(row) if row else None

    def list_runs(self, *, research_id: str | None = None, source_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        with Session(self.engine) as db:
            q = select(ScrapeRunRow).order_by(ScrapeRunRow.started_at.desc()).limit(limit)
            if research_id:
                q = q.where(ScrapeRunRow.research_id == research_id)
            if source_id:
                q = q.where(ScrapeRunRow.source_id == source_id)
            return [self._run_dict(r) for r in db.scalars(q)]

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with Session(self.engine) as db:
            row = db.get(ScrapeRunRow, run_id)
            return self._run_dict(row) if row else None

    def list_jobs(self, *, research_id: str | None = None, limit: int = 30) -> list[dict[str, Any]]:
        with Session(self.engine) as db:
            q = select(ScrapeJobRow).order_by(ScrapeJobRow.started_at.desc()).limit(limit)
            if research_id:
                q = q.where(ScrapeJobRow.research_id == research_id)
            return [self._job_dict(r) for r in db.scalars(q)]

    def record_agent_event(
        self,
        *,
        job_id: str | None,
        research_id: str,
        seq: int,
        step: str,
        agent_name: str,
        parent_step: str | None,
        status: str,
        input_data: dict[str, Any],
        output_data: dict[str, Any],
        tools_called: list[str],
        sources_retrieved: list[dict[str, Any]],
        validation: dict[str, Any],
        error: str | None,
        started_at: datetime,
        finished_at: datetime | None,
    ) -> str:
        eid = new_id()
        dur = int((finished_at - started_at).total_seconds() * 1000) if finished_at else None
        with Session(self.engine) as db:
            db.add(
                AgentEventRow(
                    id=eid,
                    job_id=job_id,
                    research_id=research_id,
                    seq=seq,
                    step=step,
                    agent_name=agent_name,
                    parent_step=parent_step,
                    status=status,
                    input_data=input_data,
                    output_data=output_data,
                    tools_called=tools_called,
                    sources_retrieved=sources_retrieved,
                    validation=validation,
                    error=error[:1000] if error else None,
                    started_at=started_at,
                    finished_at=finished_at,
                    duration_ms=dur,
                )
            )
            db.commit()
        return eid

    def activity_steps(self, job_id: str) -> list[dict[str, str]]:
        """Public timeline. Never serialize admin event payloads, errors or tool arguments."""
        with Session(self.engine) as db:
            rows = db.execute(select(AgentEventRow.agent_name, AgentEventRow.status)
                              .where(AgentEventRow.job_id == job_id).order_by(AgentEventRow.seq))
            return [{"name": name, "status": status} for name, status in rows]

    def list_agent_events(self, *, research_id: str | None = None, job_id: str | None = None, limit: int = 80) -> list[dict[str, Any]]:
        with Session(self.engine) as db:
            q = select(AgentEventRow).order_by(AgentEventRow.started_at.desc(), AgentEventRow.seq.desc()).limit(limit)
            if research_id:
                q = q.where(AgentEventRow.research_id == research_id)
            if job_id:
                q = q.where(AgentEventRow.job_id == job_id)
            return [
                {
                    "id": r.id,
                    "job_id": r.job_id,
                    "research_id": r.research_id,
                    "seq": r.seq,
                    "step": r.step,
                    "agent_name": r.agent_name,
                    "parent_step": r.parent_step,
                    "status": r.status,
                    "input_data": r.input_data or {},
                    "output_data": r.output_data or {},
                    "tools_called": r.tools_called or [],
                    "sources_retrieved": r.sources_retrieved or [],
                    "validation": r.validation or {},
                    "error": r.error,
                    "started_at": _aware(r.started_at),
                    "finished_at": _aware(r.finished_at),
                    "duration_ms": r.duration_ms,
                }
                for r in db.scalars(q)
            ]

    @staticmethod
    def _job_dict(row: ScrapeJobRow) -> dict[str, Any]:
        return {
            "id": row.id,
            "research_id": row.research_id,
            "category": row.category,
            "status": row.status,
            "progress_message": row.progress_message,
            "queries": row.queries or [],
            "sources_planned": row.sources_planned or [],
            "sources_skipped": row.sources_skipped or [],
            "candidates_created": row.candidates_created,
            "candidates_updated": row.candidates_updated,
            "conflicts_flagged": row.conflicts_flagged,
            "error": row.error,
            "started_at": _aware(row.started_at),
            "finished_at": _aware(row.finished_at),
        }

    @staticmethod
    def _run_dict(row: ScrapeRunRow) -> dict[str, Any]:
        return {
            "id": row.id,
            "job_id": row.job_id,
            "research_id": row.research_id,
            "source_id": row.source_id,
            "source_key": row.source_key,
            "purpose": row.purpose,
            "status": row.status,
            "method": row.method,
            "requests_made": row.requests_made,
            "products_discovered": row.products_discovered,
            "products_extracted": row.products_extracted,
            "extraction_failures": row.extraction_failures,
            "validation_summary": row.validation_summary or {},
            "detail": row.detail or {},
            "error": row.error,
            "started_at": _aware(row.started_at),
            "finished_at": _aware(row.finished_at),
        }
