from datetime import datetime
from ipaddress import ip_address
import os
import re
from typing import Annotated, Literal
from urllib.parse import urlsplit, urlunsplit

from pydantic import BaseModel, Field, SecretStr, TypeAdapter, field_validator, model_validator

Provider = Literal["openai", "anthropic", "gemini", "mistral", "openrouter"]
ConnectionMode = Literal["cloud", "local"]
DEFAULT_CLOUD_MODELS: dict[Provider, str] = {
    "openai": "gpt-4o-mini",
    "anthropic": "claude-sonnet-4-20250514",
    "gemini": "gemini-3.5-flash-lite",
    "mistral": "mistral-small-latest",
    "openrouter": "openrouter/auto",
}
MODEL_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]*$")
ApiKey = Annotated[SecretStr, Field(min_length=1, max_length=4096)]


def is_loopback(hostname: str) -> bool:
    if hostname == "localhost":
        return True
    try:
        return ip_address(hostname).is_loopback
    except ValueError:
        return False


def normalize_local_endpoint(value: str) -> str:
    if "\\" in value or any(character.isspace() for character in value):
        raise ValueError("Invalid local endpoint.")
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        raise ValueError("Invalid local endpoint.") from None
    host = parsed.hostname or ""
    if (
        parsed.scheme not in ("http", "https") or not host
        or parsed.username is not None or parsed.password is not None
        or parsed.query or parsed.fragment
    ):
        raise ValueError("Invalid local endpoint.")
    allowed = {item.strip().lower() for item in os.getenv("DECIMATE_LOCAL_MODEL_HOSTS", "").split(",")}
    if not is_loopback(host) and host not in allowed:
        raise ValueError("Local model host is outside the server allowlist.")
    path = parsed.path.rstrip("/")
    if not re.fullmatch(r"[/a-zA-Z0-9._-]*", path) or any(piece in (".", "..") for piece in path.split("/")):
        raise ValueError("Invalid local endpoint path.")
    if not path.endswith("/v1"):
        path += "/v1"
    if parsed.scheme == "http" and host == "localhost":
        host = "127.0.0.1"
    netloc = f"[{host}]" if ":" in host else host
    if port is not None:
        netloc += f":{port}"
    return urlunsplit((parsed.scheme, netloc, path, "", ""))


class _Connection(BaseModel):
    model: str | None = Field(default=None, max_length=180)

    @field_validator("model", mode="before")
    @classmethod
    def normalize_optional_model(cls, value: object) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("Invalid model ID.")
        cleaned = value.strip()
        return cleaned or None

    @field_validator("model")
    @classmethod
    def valid_model_segments(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if len(value) > 180 or not MODEL_ID_PATTERN.fullmatch(value) or any(part in ("", ".", "..") for part in value.split("/")):
            raise ValueError("Invalid model ID.")
        return value


class CloudConnection(_Connection):
    mode: Literal["cloud"]
    provider: Provider
    api_key: ApiKey

    @model_validator(mode="after")
    def default_cloud_model(self) -> "CloudConnection":
        if self.model is None:
            self.model = DEFAULT_CLOUD_MODELS[self.provider]
        return self


class LocalConnection(_Connection):
    mode: Literal["local"]
    base_url: str = Field(min_length=1, max_length=512)
    api_key: ApiKey | None = None

    @field_validator("base_url")
    @classmethod
    def valid_base_url(cls, value: str) -> str:
        return normalize_local_endpoint(value)


ModelConnection = Annotated[CloudConnection | LocalConnection, Field(discriminator="mode")]
connection_adapter = TypeAdapter(ModelConnection)


ModelRole = Literal["primary", "vision"]
ImageSupport = Literal["supported", "unsupported", "unknown", "disconnected"]


class ConnectionStatus(BaseModel):
    connection_id: str | None = None
    selected: bool = False
    image_support: ImageSupport = "disconnected"
    image_checked: bool = False
    json_verified: bool = False
    connected: bool
    mode: ConnectionMode | None = None
    provider: Provider | None = None
    model: str | None = None
    has_api_key: bool = False
    expires_at: datetime | None = None
