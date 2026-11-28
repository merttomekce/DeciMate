"""Admin authentication and in-memory admin session store.

Fails closed when neither DECIMATE_ADMIN_TOKEN nor DECIMATE_ADMIN_PASSWORD is set.
"""

from __future__ import annotations

import hmac
import secrets
import threading
import time
from dataclasses import dataclass

from fastapi import Request, Response

from ..config import Settings
from ..services.errors import DomainError

ADMIN_COOKIE = "decimate_admin_sid"


@dataclass
class AdminSession:
    sid: str
    username: str
    last_seen: float
    created: float


class AdminSessionStore:
    def __init__(self, ttl_seconds: int = 3600, clock=time.monotonic) -> None:  # noqa: ANN001
        self.ttl = ttl_seconds
        self._clock = clock
        self._sessions: dict[str, AdminSession] = {}
        self._lock = threading.Lock()

    def create(self, username: str) -> AdminSession:
        sid = secrets.token_urlsafe(32)
        now = self._clock()
        sess = AdminSession(sid=sid, username=username, last_seen=now, created=now)
        with self._lock:
            self._sessions[sid] = sess
        return sess

    def get(self, sid: str | None) -> AdminSession | None:
        if not sid:
            return None
        with self._lock:
            sess = self._sessions.get(sid)
            if sess is None:
                return None
            if self._clock() - sess.last_seen > self.ttl:
                self._sessions.pop(sid, None)
                return None
            sess.last_seen = self._clock()
            return sess

    def delete(self, sid: str | None) -> None:
        if not sid:
            return
        with self._lock:
            self._sessions.pop(sid, None)


def is_admin_configured(settings: Settings) -> bool:
    return bool((settings.admin_token or "").strip() or (settings.admin_password or "").strip())


def set_admin_cookie(response: Response, settings: Settings, sid: str) -> None:
    response.set_cookie(
        ADMIN_COOKIE,
        sid,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        max_age=settings.admin_session_ttl_minutes * 60,
        path="/",
    )


def clear_admin_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        ADMIN_COOKIE,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        path="/",
    )


def verify_admin_credentials(settings: Settings, *, token: str | None = None, username: str | None = None, password: str | None = None) -> str:
    if not is_admin_configured(settings):
        raise DomainError(
            "Admin monitoring is disabled until DECIMATE_ADMIN_TOKEN or DECIMATE_ADMIN_PASSWORD is configured.",
            503,
            "admin_not_configured",
        )
    configured_token = (settings.admin_token or "").strip()
    if token and configured_token and hmac.compare_digest(token.strip(), configured_token):
        return settings.admin_username
    configured_password = (settings.admin_password or "").strip()
    if (
        password is not None
        and configured_password
        and hmac.compare_digest((username or "").strip(), settings.admin_username)
        and hmac.compare_digest(password, configured_password)
    ):
        return settings.admin_username
    raise DomainError("Invalid administrator credentials.", 401, "invalid_admin_credentials")


def require_admin(request: Request) -> AdminSession:
    svc = request.app.state.services
    settings: Settings = svc.settings
    if not is_admin_configured(settings):
        raise DomainError(
            "Admin monitoring is disabled until DECIMATE_ADMIN_TOKEN or DECIMATE_ADMIN_PASSWORD is configured.",
            503,
            "admin_not_configured",
        )
    sess = svc.admin_sessions.get(request.cookies.get(ADMIN_COOKIE))
    if sess is not None:
        return sess

    configured_token = (settings.admin_token or "").strip()
    auth = request.headers.get("authorization", "")
    bearer = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
    header_token = request.headers.get("x-admin-token", "").strip()
    supplied = bearer or header_token
    if supplied and configured_token and hmac.compare_digest(supplied, configured_token):
        now = svc.admin_sessions._clock()
        return AdminSession(sid="token", username=settings.admin_username, last_seen=now, created=now)

    raise DomainError("Administrator authentication is required.", 401, "admin_auth_required")
