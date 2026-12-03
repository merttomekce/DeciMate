from contextlib import closing
from pathlib import Path
import sqlite3
from time import time_ns
from typing import Literal

from pydantic import ConfigDict, field_validator, model_validator

from .config import Provider, _Connection, normalize_local_endpoint


class ModelProfile(_Connection):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["local", "cloud"]
    provider: Provider | None = None
    base_url: str | None = None

    @field_validator("base_url")
    @classmethod
    def normalize_base(cls, value: str | None) -> str | None:
        return normalize_local_endpoint(value) if value else None

    @model_validator(mode="after")
    def matching_mode(self) -> "ModelProfile":
        if self.mode == "local" and (self.base_url is None or self.provider is not None):
            raise ValueError("Local profiles require an endpoint.")
        if self.mode == "cloud" and (self.provider is None or self.base_url is not None):
            raise ValueError("Cloud profiles require a provider.")
        return self


class ModelProfiles:
    """Reusable non-secret model presets for one local workspace."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def load(self) -> list[ModelProfile]:
        if not self._path.exists():
            return []
        with closing(sqlite3.connect(self._path)) as connection:
            self._create(connection)
            rows = connection.execute("SELECT settings FROM model_profiles ORDER BY updated_at DESC").fetchall()
        return [ModelProfile.model_validate_json(row[0]) for row in rows]

    def save(self, profile: ModelProfile) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self._path)) as connection, connection:
            self._create(connection)
            connection.execute(
                "INSERT INTO model_profiles (settings, updated_at) VALUES (?, ?) "
                "ON CONFLICT(settings) DO UPDATE SET updated_at = excluded.updated_at",
                (profile.model_dump_json(), time_ns()),
            )

    @staticmethod
    def _create(connection: sqlite3.Connection) -> None:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS model_profiles (settings TEXT PRIMARY KEY, updated_at INTEGER NOT NULL)"
        )
