"""In-memory browser-session store. Holds LLM credentials. Never persisted, never logged.

The opaque session id travels in an HttpOnly cookie. Expiry is enforced here on the
server (idle TTL), not by the browser.
"""

from __future__ import annotations

import secrets
import threading
import time
from dataclasses import dataclass, field

from .base import LLMClient, LLMUnavailable
from .redact import forget_secret, register_secret


@dataclass
class LLMConfig:
    mode: str  # local | cloud
    model: str  # as entered by the user
    litellm_model: str
    provider: str | None = None
    base_url: str | None = None
    api_key: str | None = field(default=None, repr=False)

    def public(self) -> dict:
        return {"mode": self.mode, "provider": self.provider, "model": self.model, "base_url": self.base_url, "has_api_key": bool(self.api_key)}


class LLMHandle:
    """What research runs hold. Revoking it (disconnect/expiry) cuts off further model calls
    even for a run that is still in flight."""

    def __init__(self, config: LLMConfig, client_factory) -> None:  # noqa: ANN001
        self.config = config
        self._factory = client_factory
        self.revoked = False
        self._client: LLMClient | None = None

    def client(self) -> LLMClient:
        if self.revoked:
            raise LLMUnavailable("Model credentials were removed (disconnected or session expired).")
        if self._client is None:
            self._client = self._factory(self.config)
        return self._client

    def revoke(self) -> None:
        self.revoked = True
        forget_secret(self.config.api_key)
        self.config.api_key = None
        self._client = None


@dataclass
class BrowserSession:
    sid: str
    owner_id: str
    last_seen: float
    created: float
    handle: LLMHandle | None = None


class SessionStore:
    def __init__(self, ttl_seconds: int, clock=time.monotonic) -> None:  # noqa: ANN001
        self.ttl = ttl_seconds
        self._clock = clock
        self._sessions: dict[str, BrowserSession] = {}
        self._lock = threading.Lock()

    def create(self, owner_id: str) -> BrowserSession:
        sid = secrets.token_urlsafe(32)
        now = self._clock()
        s = BrowserSession(sid, owner_id, now, now)
        with self._lock:
            self._sessions[sid] = s
        return s

    def get(self, sid: str | None) -> BrowserSession | None:
        if not sid:
            return None
        with self._lock:
            s = self._sessions.get(sid)
            if s is None:
                return None
            if self._clock() - s.last_seen > self.ttl:
                self._drop_locked(sid)
                return None
            s.last_seen = self._clock()
            return s

    def set_llm(self, s: BrowserSession, handle: LLMHandle) -> None:
        with self._lock:
            if s.handle:
                s.handle.revoke()
            s.handle = handle
            register_secret(handle.config.api_key)

    def clear_llm(self, s: BrowserSession) -> None:
        with self._lock:
            if s.handle:
                s.handle.revoke()
            s.handle = None

    def delete(self, sid: str) -> None:
        with self._lock:
            self._drop_locked(sid)

    def purge_expired(self) -> int:
        with self._lock:
            now = self._clock()
            dead = [sid for sid, s in self._sessions.items() if now - s.last_seen > self.ttl]
            for sid in dead:
                self._drop_locked(sid)
            return len(dead)

    def _drop_locked(self, sid: str) -> None:
        s = self._sessions.pop(sid, None)
        if s and s.handle:
            s.handle.revoke()

    def __len__(self) -> int:
        return len(self._sessions)
