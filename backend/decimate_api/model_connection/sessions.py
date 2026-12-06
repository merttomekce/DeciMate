from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from secrets import token_urlsafe
from time import monotonic

from .config import CloudConnection, ConnectionStatus, ModelConnection

COOKIE_NAME = "decimate_model_session"


@dataclass(frozen=True, repr=False)
class ModelSession:
    connection: ModelConnection
    deadline: float
    expires_at: datetime
    owner_session: str | None

    def status(self) -> ConnectionStatus:
        return ConnectionStatus(
            connected=True,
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
    ) -> tuple[str, ModelSession]:
        self.expire()
        self.disconnect(previous_token, owner_session)
        token = token_urlsafe(32)
        session = ModelSession(
            connection=connection,
            deadline=self._clock() + self._ttl_seconds,
            expires_at=datetime.now(UTC) + timedelta(seconds=self._ttl_seconds),
            owner_session=owner_session,
        )
        self._sessions[token] = session
        return token, session

    def get(self, token: str | None, owner_session: str | None = None) -> ModelSession | None:
        self.expire()
        session = self._sessions.get(token) if token else None
        return session if session and session.owner_session == owner_session else None

    def disconnect(self, token: str | None, owner_session: str | None = None) -> None:
        if token and self.get(token, owner_session):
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
