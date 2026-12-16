import logging
import re
import sqlite3
from datetime import UTC, datetime
from time import monotonic, time
from typing import Any, Literal

from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from starlette.types import ASGIApp, Message, Receive, Scope, Send

Area = Literal["account", "research", "model", "admin"]
Outcome = Literal["ok", "rejected", "error"]
RETENTION_SECONDS = 30 * 24 * 60 * 60
IDENTIFIER = re.compile(r"[a-f0-9]{32}")
logger = logging.getLogger(__name__)


class LoggedHttpRequest(BaseModel):
    method: str
    url: str
    headers: dict[str, str] = Field(default_factory=dict)
    body: dict[str, Any] | str | None = None


class Activity(BaseModel):
    id: int
    at: datetime
    area: Area
    action: str
    outcome: Outcome
    status: int
    duration_ms: int | None
    actor_id: str | None
    target_id: str | None
    http_request: LoggedHttpRequest | None = None


def setup_activity(db: sqlite3.Connection) -> None:
    db.execute("""
        CREATE TABLE IF NOT EXISTS activity (
            id INTEGER PRIMARY KEY AUTOINCREMENT, at INTEGER NOT NULL,
            area TEXT NOT NULL, action TEXT NOT NULL, outcome TEXT NOT NULL,
            status INTEGER NOT NULL, duration_ms INTEGER, actor_id TEXT, target_id TEXT,
            http_request TEXT
        )
    """)
    cols = {row[1] for row in db.execute("PRAGMA table_info(activity)")}
    if "http_request" not in cols:
        db.execute("ALTER TABLE activity ADD COLUMN http_request TEXT")
    db.execute("CREATE INDEX IF NOT EXISTS ix_activity_at ON activity (at)")
    db.execute("CREATE INDEX IF NOT EXISTS ix_activity_target ON activity (target_id, id)")
    db.execute("CREATE INDEX IF NOT EXISTS ix_activity_actor ON activity (actor_id, id)")


def record_activity(
    db: sqlite3.Connection, area: Area, action: str, status: int,
    *, elapsed: int | None = None, actor: str | None = None, target: str | None = None, failed: bool = False,
    http_request: LoggedHttpRequest | dict[str, Any] | None = None,
) -> None:
    current = int(time())
    outcome = "error" if failed or status >= 500 else "rejected" if status >= 400 else "ok"
    req_json = LoggedHttpRequest.model_validate(http_request).model_dump_json() if http_request is not None else None
    db.execute(
        "INSERT INTO activity (at, area, action, outcome, status, duration_ms, actor_id, target_id, http_request) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (current, area, action, outcome, status, elapsed, actor, target, req_json),
    )
    db.execute("DELETE FROM activity WHERE at < ?", (current - RETENTION_SECONDS,))


def list_activity(
    db: sqlite3.Connection, *, before: int | None = None, area: Area | None = None, outcome: Outcome | None = None,
    target: str | None = None, actor: str | None = None, subject: str | None = None,
) -> list[Activity]:
    rows = db.execute(
        """
        SELECT id, at, area, action, outcome, status, duration_ms, actor_id, target_id, http_request
        FROM activity WHERE at >= ?
        AND (? IS NULL OR id < ?) AND (? IS NULL OR area = ?) AND (? IS NULL OR outcome = ?)
        AND (? IS NULL OR target_id = ?) AND (? IS NULL OR actor_id = ?)
        AND (? IS NULL OR actor_id = ? OR target_id = ?)
        ORDER BY id DESC LIMIT 41
        """,
        (int(time()) - RETENTION_SECONDS, before, before, area, area, outcome, outcome,
         target, target, actor, actor, subject, subject, subject),
    )
    return [
        Activity(
            id=id_, at=datetime.fromtimestamp(at, UTC), area=group, action=action, outcome=result,
            status=status, duration_ms=duration, actor_id=actor_id, target_id=target_id,
            http_request=LoggedHttpRequest.model_validate_json(http_req) if http_req else None,
        )
        for id_, at, group, action, result, status, duration, actor_id, target_id, http_req in rows
    ]


_OPERATIONS: dict[tuple[str, str], tuple[Area, str]] = {
    ("POST", "/api/account/register"): ("account", "Account created"),
    ("POST", "/api/account/login"): ("account", "Sign in"),
    ("POST", "/api/account/logout"): ("account", "Sign out"),
    ("POST", "/api/account/admin-setup"): ("admin", "Administrator setup"),
    ("POST", "/api/research"): ("research", "Demo brief drafted"),
    ("POST", "/api/agent-model/research"): ("research", "Model brief drafted"),
    ("POST", "/api/research/{research_id}/needs-reply"): ("research", "Follow-up recorded"),
    ("POST", "/api/agent-model/research/{research_id}/needs-reply"): ("research", "Model follow-up recorded"),
    ("PUT", "/api/research/{research_id}/brief"): ("research", "Brief confirmed"),
    ("POST", "/api/research/{research_id}/run"): ("research", "Demo product search"),
    ("POST", "/api/research/{research_id}/discover"): ("research", "Automated product discovery"),
    ("POST", "/api/research/{research_id}/candidates/{candidate_id}/evidence"): ("research", "Evidence provided"),
    ("POST", "/api/research/{research_id}/candidates/{candidate_id}/recheck"): ("research", "Product recheck requested"),
    ("POST", "/api/agent-model/research/{research_id}/run"): ("research", "Model product search"),
    ("POST", "/api/research/{research_id}/candidates"): ("research", "Product added"),
    ("POST", "/api/research/{research_id}/candidates/{candidate_id}/decision"): ("research", "Product decision"),
    ("PUT", "/api/research/{research_id}/selection"): ("research", "Final choice updated"),
    ("POST", "/api/agent-model/session"): ("model", "Model connected"),
    ("POST", "/api/agent-model/session/vision"): ("model", "Image support checked"),
    ("POST", "/api/listings/analyze"): ("model", "Listing photo analyzed"),
    ("POST", "/api/agent-model/session/test"): ("model", "Model connection tested"),
    ("DELETE", "/api/agent-model/session"): ("model", "Model disconnected"),
    ("POST", "/api/agent-model/profiles"): ("model", "Model settings saved"),
    ("PATCH", "/api/admin/accounts/{account_id}"): ("admin", "Account access updated"),
    ("POST", "/api/admin/accounts/{account_id}/revoke-sessions"): ("admin", "Account sessions revoked"),
    ("GET", "/api/admin/research/{research_id}"): ("admin", "Research audit opened"),
    ("POST", "/api/admin/scraping/sources"): ("admin", "Scraping source created"),
    ("PATCH", "/api/admin/scraping/sources/{source_id}"): ("admin", "Scraping source updated"),
    ("POST", "/api/admin/scraping/sources/{source_id}/test"): ("admin", "Scraping source tested"),
}
_DECISIONS = {"shortlist": "Product shortlisted", "eliminate": "Product dismissed", "undo": "Product decision undone"}
_ACCOUNT_ACCESS = {True: "Account enabled", False: "Account disabled"}


def _id(value: object) -> str | None:
    return value if isinstance(value, str) and IDENTIFIER.fullmatch(value) else None


class ActivityMiddleware:
    def __init__(self, app: ASGIApp, database) -> None:
        self.app = app
        self.database = database

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith("/api/"):
            await self.app(scope, receive, send)
            return
        status = 500
        started = monotonic()

        async def observe(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, observe)
        finally:
            route = getattr(scope.get("route"), "path", "")
            operation = _OPERATIONS.get((scope["method"], route))
            if operation is None and route.startswith("/api/admin/") and status >= 400:
                operation = ("admin", "Admin request denied" if status < 500 else "Admin request failed")
            if operation is not None:
                area, action = operation
                state = scope.get("state", {})
                params = scope.get("path_params", {})
                actor = _id(state.get("audit_actor"))
                target = _id(state.get("audit_target") or params.get("research_id") or params.get("account_id"))
                action = _DECISIONS.get(state.get("audit_decision"), action)
                action = _ACCOUNT_ACCESS.get(state.get("audit_enabled"), action)
                elapsed = round((monotonic() - started) * 1000)
                await run_in_threadpool(
                    self._record, area, action, status, elapsed, actor, target,
                    bool(state.get("audit_failed")), state.get("audit_http_request"),
                )

    def _record(
        self, area: Area, action: str, status: int, elapsed: int,
        actor: str | None, target: str | None, failed: bool,
        http_request: LoggedHttpRequest | dict[str, Any] | None = None,
    ) -> None:
        try:
            with self.database() as db:
                record_activity(
                    db, area, action, status, elapsed=elapsed, actor=actor, target=target,
                    failed=failed, http_request=http_request,
                )
        except sqlite3.Error:
            logger.error("Could not persist DeciMate activity metadata.")
