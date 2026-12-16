from asyncio import Lock
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from secrets import token_urlsafe
from time import monotonic

from .config import CloudConnection, ConnectionStatus, ImageSupport, ModelConnection, ModelRole

COOKIE_NAME = "decimate_model_session"
VISION_COOKIE = "decimate_vision_session"


def model_cookie(role: ModelRole) -> str:
    return VISION_COOKIE if role == "vision" else COOKIE_NAME


@dataclass(repr=False)
class ModelSession:
    connection: ModelConnection
    deadline: float
    expires_at: datetime
    owner_session: str | None
    role: ModelRole = "primary"
    connection_id: str = field(default_factory=lambda: token_urlsafe(16))
    image_support: ImageSupport = "unknown"
    image_checked: bool = False
    text_json: bool = False
    image_json: bool = False
    check_lock: Lock = field(default_factory=Lock)

    def status(self) -> ConnectionStatus:
        return ConnectionStatus(
            connected=True, selected=True, connection_id=self.connection_id,
            image_support=self.image_support, image_checked=self.image_checked,
            json_verified=self.text_json or self.image_json,
            mode=self.connection.mode,
            provider=self.connection.provider if isinstance(self.connection, CloudConnection) else None,
            model=self.connection.model,
            has_api_key=self.connection.api_key is not None,
            expires_at=self.expires_at,
        )


class ModelSessions:
    def __init__(self, *, ttl_seconds: int = 1800, clock: Callable[[], float] = monotonic) -> None:
        self._ttl_seconds = ttl_seconds
        self._clock = clock
        self._sessions: dict[str, ModelSession] = {}

    def connect(
        self, connection: ModelConnection, previous_token: str | None, owner_session: str | None = None,
        role: ModelRole = "primary",
    ) -> tuple[str, ModelSession]:
        self.expire()
        self.disconnect(previous_token, owner_session, role)
        token = token_urlsafe(32)
        session = ModelSession(
            connection=connection,
            deadline=self._clock() + self._ttl_seconds,
            expires_at=datetime.now(UTC) + timedelta(seconds=self._ttl_seconds),
            owner_session=owner_session, role=role,
        )
        self._sessions[token] = session
        return token, session

    def get(self, token: str | None, owner_session: str | None = None, role: ModelRole = "primary") -> ModelSession | None:
        self.expire()
        session = self._sessions.get(token) if token else None
        return session if session and session.role == role and session.owner_session == owner_session else None

    def disconnect(self, token: str | None, owner_session: str | None = None, role: ModelRole = "primary") -> None:
        if token and self.get(token, owner_session, role):
            self._sessions.pop(token, None)

    def disconnect_owner(self, owner_session: str) -> None:
        for token in [token for token, session in self._sessions.items() if session.owner_session == owner_session]:
            del self._sessions[token]

    def expire(self) -> None:
        cursor = self._clock()
        for token in [token for token, session in self._sessions.items() if session.deadline <= cursor]:
            del self._sessions[token]

    def clear(self) -> None:
        self._sessions.clear()
