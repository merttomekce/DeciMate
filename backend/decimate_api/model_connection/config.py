from datetime import datetime
from ipaddress import ip_address
import os
import re
from typing import Annotated, Literal
from urllib.parse import urlsplit, urlunsplit

from pydantic import BaseModel, Field, SecretStr, StringConstraints, TypeAdapter, field_validator

Provider = Literal["openai", "anthropic", "gemini", "openrouter"]
ConnectionMode = Literal["cloud", "local"]
ModelId = Annotated[str, StringConstraints(
    strip_whitespace=True, min_length=1, max_length=180, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]*$",
)]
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
    model: ModelId

    @field_validator("model")
    @classmethod
    def valid_model_segments(cls, value: str) -> str:
        if any(part in ("", ".", "..") for part in value.split("/")):
            raise ValueError("Invalid model ID.")
        return value


class CloudConnection(_Connection):
    mode: Literal["cloud"]
    provider: Provider
    api_key: ApiKey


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


class ConnectionStatus(BaseModel):
    connected: bool
    mode: ConnectionMode | None = None
    provider: Provider | None = None
    model: str | None = None
    expires_at: datetime | None = None
