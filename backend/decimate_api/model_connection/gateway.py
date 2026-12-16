import os
from typing import Any, Protocol

import httpx

from .catalog import CatalogRequest, ModelCatalog, list_catalog, recognizable_provider
from .config import DEFAULT_CLOUD_MODELS, MODEL_ID_PATTERN, CloudConnection, LocalConnection, ModelConnection

CLOUD_ENDPOINTS = {
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com",
    "gemini": "https://generativelanguage.googleapis.com/v1beta",
    "mistral": "https://api.mistral.ai/v1",
    "openrouter": "https://openrouter.ai/api/v1",
}


def _clean_gemini_model(raw_model: str) -> str:
    return raw_model.removeprefix("gemini/").removeprefix("models/")


def model_json(text: str) -> str:
    text = text.strip()
    fence = "```"
    if text.startswith(fence) and text.endswith(fence) and "\n" in text:
        return text.split("\n", 1)[1][:-3].strip()
    return text


class ModelUnavailable(Exception):
    """The configured model could not complete the requested operation."""


class ImageUnsupported(ModelUnavailable):
    """The endpoint explicitly rejected image input for this model."""


class ModelKeyRejected(ModelUnavailable):
    """The upstream model endpoint rejected authentication."""


class ModelRateLimited(ModelUnavailable):
    """The upstream model endpoint rate-limited the request."""


def describe_outbound_request(
    connection: ModelConnection, system: str, prompt: str, *, max_tokens: int,
) -> dict[str, Any]:
    """Return a secret-redacted representation of the outbound HTTP request sent to the model provider."""
    if isinstance(connection, LocalConnection):
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if connection.api_key is not None:
            headers["Authorization"] = "Bearer [REDACTED]"
        return {
            "method": "POST",
            "url": f"{connection.base_url}/chat/completions",
            "headers": headers,
            "body": {
                "model": connection.model or "default",
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
                "max_tokens": max_tokens,
                "stream": False,
            },
        }

    provider = connection.provider
    raw_model = connection.model or DEFAULT_CLOUD_MODELS[provider]
    if provider == "anthropic":
        return {
            "method": "POST",
            "url": f"{CLOUD_ENDPOINTS['anthropic']}/v1/messages",
            "headers": {
                "Content-Type": "application/json",
                "x-api-key": "[REDACTED]",
                "anthropic-version": "2023-06-01",
            },
            "body": {
                "model": raw_model.removeprefix("anthropic/"),
                "system": system,
                "messages": [{"role": "user", "content": prompt}],
                "max_tokens": max_tokens,
            },
        }
    if provider == "gemini":
        gmodel = _clean_gemini_model(raw_model)
        return {
            "method": "POST",
            "url": f"{CLOUD_ENDPOINTS['gemini']}/models/{gmodel}:generateContent",
            "headers": {
                "Content-Type": "application/json",
                "x-goog-api-key": "[REDACTED]",
            },
            "body": {
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {"maxOutputTokens": max_tokens},
            },
        }
    sent_model = (
        raw_model
        if (provider == "openrouter" and raw_model == "openrouter/auto")
        else raw_model.removeprefix(provider + "/")
    )
    return {
        "method": "POST",
        "url": f"{CLOUD_ENDPOINTS[provider]}/chat/completions",
        "headers": {
            "Content-Type": "application/json",
            "Authorization": "Bearer [REDACTED]",
        },
        "body": {
            "model": sent_model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            "max_tokens": max_tokens,
        },
    }


class ModelGatewayPort(Protocol):
    async def complete(
        self, connection: ModelConnection, system: str, prompt: str, *, max_tokens: int, photo: str | None = None,
    ) -> str: ...


class ModelGateway:
    def __init__(self, *, local_transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._local_transport = local_transport

    async def complete(
        self, connection: ModelConnection, system: str, prompt: str, *, max_tokens: int, photo: str | None = None,
    ) -> str:
        messages: list[dict] = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
        if photo:
            messages[1]["content"] = [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + photo}},
            ]
        try:
            if isinstance(connection, CloudConnection):
                content = await self._cloud(connection, messages, max_tokens)
            else:
                content = await self._local(connection, messages, max_tokens)
        except Exception as exc:
            status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else getattr(exc, "status_code", None)
            err_text = str(exc).lower()
            if status in (401, 403) or (
                status == 400 and ("api_key_invalid" in err_text or "api key not valid" in err_text)
            ):
                raise ModelKeyRejected from None
            if status == 429 or type(exc).__name__ == "RateLimitError":
                raise ModelRateLimited from None
            if photo and status in (400, 422):
                message = exc.response.text[:2048].lower() if isinstance(exc, httpx.HTTPStatusError) else err_text[:2048]
                if any(reason in message for reason in (
                    "does not support image", "doesn't support image", "does not support vision",
                    "image input is not supported", "image inputs are not supported",
                    "images are not supported", "image_url is only supported by certain models",
                    "model does not support multimodal",
                )):
                    raise ImageUnsupported from None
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
        raw_model = connection.model or DEFAULT_CLOUD_MODELS[provider]
        if provider == "gemini":
            model = "gemini/" + _clean_gemini_model(raw_model)
        elif provider == "openrouter" and raw_model == "openrouter/auto":
            model = "openrouter/openrouter/auto"
        else:
            model = provider + "/" + raw_model.removeprefix(provider + "/")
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

    async def catalog(self, request: CatalogRequest) -> ModelCatalog:
        key = request.api_key.get_secret_value() if request.api_key else ""
        local = isinstance(request, LocalConnection)
        detected = None if local else recognizable_provider(key)
        if not local and request.provider and detected and request.provider != detected:
            raise ModelKeyRejected
        provider = None if local else request.provider or detected
        if not local and provider is None:
            return ModelCatalog(needs_provider=True)
        endpoint = request.base_url if local else CLOUD_ENDPOINTS[provider]
        try:
            async with httpx.AsyncClient(
                transport=self._local_transport if local else None,
                timeout=httpx.Timeout(8, connect=4), follow_redirects=False, trust_env=False,
            ) as client:
                models = await list_catalog(client, endpoint, provider, key)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in (401, 403):
                raise ModelKeyRejected from None
            if exc.response.status_code == 429:
                raise ModelRateLimited from None
            raise ModelUnavailable from None
        except (httpx.HTTPError, ValueError):
            raise ModelUnavailable from None
        return ModelCatalog(provider=provider, models=models)

    async def resolve_local_model(self, connection: LocalConnection) -> str:
        if connection.model:
            return connection.model
        headers = {}
        if connection.api_key is not None:
            headers["Authorization"] = f"Bearer {connection.api_key.get_secret_value()}"
        try:
            async with httpx.AsyncClient(
                transport=self._local_transport, timeout=httpx.Timeout(5, connect=3),
                follow_redirects=False, trust_env=False,
            ) as client:
                response = await client.get(connection.base_url + "/models", headers=headers)
            if response.status_code == 200:
                items = response.json().get("data")
                if isinstance(items, list):
                    for item in items:
                        mid = item.get("id") if isinstance(item, dict) else None
                        if (
                            isinstance(mid, str)
                            and 1 <= len(mid) <= 180
                            and MODEL_ID_PATTERN.fullmatch(mid)
                            and not any(part in ("", ".", "..") for part in mid.split("/"))
                        ):
                            return mid
        except (httpx.HTTPError, ValueError):
            pass
        return "default"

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
                json={"model": connection.model or "default", "messages": messages, "max_tokens": max_tokens, "stream": False},
            )
            result.raise_for_status()
        return result.json()["choices"][0]["message"]["content"]
