import os
from typing import Protocol

import httpx

from .config import CloudConnection, LocalConnection, ModelConnection

CLOUD_ENDPOINTS = {
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com",
    "gemini": "https://generativelanguage.googleapis.com",
    "openrouter": "https://openrouter.ai/api/v1",
}


class ModelUnavailable(Exception):
    """The configured model could not complete the requested operation."""


class ModelKeyRejected(ModelUnavailable):
    """The upstream model endpoint rejected authentication."""


class ModelGatewayPort(Protocol):
    async def complete(
        self, connection: ModelConnection, system: str, prompt: str, *, max_tokens: int,
    ) -> str: ...


class ModelGateway:
    def __init__(self, *, local_transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._local_transport = local_transport

    async def complete(
        self, connection: ModelConnection, system: str, prompt: str, *, max_tokens: int,
    ) -> str:
        messages = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
        try:
            if isinstance(connection, CloudConnection):
                content = await self._cloud(connection, messages, max_tokens)
            else:
                content = await self._local(connection, messages, max_tokens)
        except Exception as exc:
            status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else getattr(exc, "status_code", None)
            if status in (401, 403):
                raise ModelKeyRejected from None
            raise ModelUnavailable("The model request failed.") from None
        if not isinstance(content, str) or not content.strip():
            raise ModelUnavailable("The model returned no text.")
        return content.strip()

    async def _cloud(self, connection: CloudConnection, messages: list[dict], max_tokens: int) -> str:
        os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
        import litellm

        litellm.suppress_debug_info = True
        litellm.telemetry = False
        litellm.turn_off_message_logging = True
        provider = connection.provider
        model = provider + "/" + connection.model.removeprefix(provider + "/")
        result = await litellm.acompletion(
            model=model,
            messages=messages,
            api_key=connection.api_key.get_secret_value(),
            api_base=CLOUD_ENDPOINTS[provider],
            timeout=25,
            max_tokens=max_tokens,
            num_retries=0,
            **{"no-log": True},
        )
        return result.choices[0].message.content

    async def _local(self, connection: LocalConnection, messages: list[dict], max_tokens: int) -> str:
        headers = {}
        if connection.api_key is not None:
            headers["Authorization"] = f"Bearer {connection.api_key.get_secret_value()}"
        async with httpx.AsyncClient(
            transport=self._local_transport, timeout=httpx.Timeout(120, connect=5),
            follow_redirects=False, trust_env=False,
        ) as client:
            result = await client.post(
                connection.base_url + "/chat/completions",
                headers=headers,
                json={"model": connection.model, "messages": messages, "max_tokens": max_tokens, "stream": False},
            )
            result.raise_for_status()
        return result.json()["choices"][0]["message"]["content"]
