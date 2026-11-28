"""LiteLLM-backed client. litellm is imported lazily so unit tests and the decision engine
never pay for (or depend on) it."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, TypeVar

from pydantic import BaseModel

from .base import LLMClient, LLMError, LLMUnavailable, extract_json, parse_model
from .redact import redact
from .sessions import LLMConfig

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


def _litellm():  # noqa: ANN202
    import litellm

    litellm.suppress_debug_info = True
    litellm.drop_params = True
    litellm.set_verbose = False
    return litellm


def model_capabilities(litellm_model: str) -> dict[str, Any]:
    """What LiteLLM knows about the model. ``None`` means unknown (typical for local models)."""
    try:
        litellm = _litellm()
        info = litellm.get_model_info(litellm_model)
    except Exception:  # noqa: BLE001
        return {"tool_calling": None, "structured_output": None, "known_to_litellm": False}
    return {
        "tool_calling": info.get("supports_function_calling"),
        "structured_output": info.get("supports_response_schema"),
        "known_to_litellm": True,
    }


class LiteLLMClient:
    def __init__(self, config: LLMConfig, timeout: float = 120.0) -> None:
        self._c = config
        self._timeout = timeout

    def _kwargs(self) -> dict[str, Any]:
        kw: dict[str, Any] = {"model": self._c.litellm_model, "timeout": self._timeout}
        if self._c.base_url:
            kw["api_base"] = self._c.base_url
        if self._c.api_key:
            kw["api_key"] = self._c.api_key
        elif self._c.mode == "local":
            kw["api_key"] = "not-needed"  # OpenAI-compatible local servers ignore it
        return kw

    async def _call(self, messages: list[dict[str, str]], temperature: float, json_mode: bool) -> str:
        litellm = _litellm()
        kw = self._kwargs()
        if json_mode:
            kw["response_format"] = {"type": "json_object"}
        try:
            resp = await litellm.acompletion(messages=messages, temperature=temperature, **kw)
        except Exception as exc:  # noqa: BLE001
            if json_mode:  # some endpoints reject response_format: retry in plain prompt mode
                kw.pop("response_format", None)
                try:
                    resp = await litellm.acompletion(messages=messages, temperature=temperature, **kw)
                except Exception as exc2:  # noqa: BLE001
                    raise LLMError(redact(f"{type(exc2).__name__}: {exc2}")) from None
            else:
                raise LLMError(redact(f"{type(exc).__name__}: {exc}")) from None
        content = resp.choices[0].message.content
        if not content:
            raise LLMError("Model returned an empty response.")
        return content

    async def complete_text(self, system: str, user: str, temperature: float = 0.2) -> str:
        return await self._call([{"role": "system", "content": system}, {"role": "user", "content": user}], temperature, False)

    async def complete_json(self, system: str, user: str, schema: type[T], temperature: float = 0.0) -> T:
        import json

        sys_prompt = f"{system}\n\nReply with ONE JSON object only, no prose, matching this JSON Schema:\n{json.dumps(schema.model_json_schema())}"
        messages = [{"role": "system", "content": sys_prompt}, {"role": "user", "content": user}]
        text = await self._call(messages, temperature, True)
        try:
            return parse_model(text, schema)
        except LLMError as first:
            messages += [{"role": "assistant", "content": text[:4000]}, {"role": "user", "content": f"That was invalid ({first}). Return only corrected JSON."}]
            text = await self._call(messages, temperature, True)
            return parse_model(text, schema)


def build_client(config: LLMConfig) -> LLMClient:
    return LiteLLMClient(config)


async def probe(client: LLMClient) -> dict[str, Any]:
    """Live check used by /llm/test: can the model follow a JSON instruction?"""
    import time

    class Ping(BaseModel):
        ok: bool

    t0 = time.perf_counter()
    try:
        out = await asyncio.wait_for(client.complete_json("You are a connectivity test.", 'Return {"ok": true}.', Ping), 90)
        return {"reachable": True, "json_output_works": out.ok, "latency_ms": int((time.perf_counter() - t0) * 1000), "error": None}
    except LLMUnavailable as exc:
        return {"reachable": False, "json_output_works": False, "latency_ms": None, "error": str(exc)}
    except (LLMError, TimeoutError) as exc:
        return {"reachable": False, "json_output_works": False, "latency_ms": None, "error": redact(str(exc) or "timeout")}
