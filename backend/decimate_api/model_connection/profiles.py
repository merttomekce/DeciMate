from contextlib import closing
from pathlib import Path
import sqlite3
from time import time_ns
from typing import Literal

from pydantic import ConfigDict, field_validator, model_validator

from .config import DEFAULT_CLOUD_MODELS, Provider, _Connection, normalize_local_endpoint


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
        if self.mode == "cloud" and self.provider is not None and self.model is None:
            self.model = DEFAULT_CLOUD_MODELS[self.provider]
        return self


class ModelProfiles:
    """Reusable non-secret model presets for one local account."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def load(self, owner: str) -> list[ModelProfile]:
        if not self._path.exists():
            return []
        with closing(sqlite3.connect(self._path)) as connection:
            self._create(connection)
            rows = connection.execute(
                "SELECT settings FROM account_model_profiles WHERE owner = ? ORDER BY updated_at DESC", (owner,),
            ).fetchall()
        return [ModelProfile.model_validate_json(row[0]) for row in rows]

    def save(self, owner: str, profile: ModelProfile) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self._path)) as connection, connection:
            self._create(connection)
            connection.execute(
                "INSERT INTO account_model_profiles (owner, settings, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(owner, settings) DO UPDATE SET updated_at = excluded.updated_at",
                (owner, profile.model_dump_json(), time_ns()),
            )

    def remove(self, owner: str, profile: ModelProfile) -> None:
        if not self._path.exists():
            return
        with closing(sqlite3.connect(self._path)) as connection, connection:
            self._create(connection)
            connection.execute(
                "DELETE FROM account_model_profiles WHERE owner = ? AND settings = ?",
                (owner, profile.model_dump_json()),
            )

    @staticmethod
    def _create(connection: sqlite3.Connection) -> None:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS account_model_profiles "
            "(owner TEXT NOT NULL, settings TEXT NOT NULL, updated_at INTEGER NOT NULL, PRIMARY KEY(owner, settings))"
        )
