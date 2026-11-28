"""LLM abstraction used by every agent. Agents depend on this protocol, not on LiteLLM."""

from __future__ import annotations

import json
import re
from typing import Protocol, TypeVar

from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)


class LLMUnavailable(Exception):
    """No usable model is connected (or credentials were revoked/expired)."""


class LLMError(Exception):
    pass


class LLMClient(Protocol):
    async def complete_text(self, system: str, user: str, temperature: float = 0.2) -> str: ...

    async def complete_json(self, system: str, user: str, schema: type[T], temperature: float = 0.0) -> T: ...


def extract_json(text: str) -> object:
    """Tolerant JSON extraction: fenced blocks, leading prose, trailing commentary."""
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    start = min([i for i in (text.find("{"), text.find("[")) if i >= 0], default=-1)
    if start < 0:
        raise LLMError("Model did not return JSON.")
    dec = json.JSONDecoder()
    try:
        obj, _ = dec.raw_decode(text[start:])
        return obj
    except json.JSONDecodeError as exc:
        raise LLMError(f"Model returned malformed JSON: {exc.msg}") from exc


def parse_model(text: str, schema: type[T]) -> T:
    try:
        return schema.model_validate(extract_json(text))
    except ValidationError as exc:
        raise LLMError(f"Model output did not match the expected schema: {exc.error_count()} errors") from exc
