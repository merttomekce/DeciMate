from typing import Annotated, Literal

import httpx
from pydantic import BaseModel, Field, TypeAdapter

from .config import ApiKey, LocalConnection, MODEL_ID_PATTERN, Provider


class CloudCatalogRequest(BaseModel):
    mode: Literal["cloud"]
    api_key: ApiKey | None = None
    provider: Provider | None = None


CatalogRequest = Annotated[LocalConnection | CloudCatalogRequest, Field(discriminator="mode")]
catalog_adapter = TypeAdapter(CatalogRequest)


class ModelOption(BaseModel):
    id: str
    label: str
    image_input: bool | None = Field(default=None, exclude_if=lambda value: value is None)


class ModelCatalog(BaseModel):
    provider: Provider | None = None
    needs_provider: bool = False
    models: list[ModelOption] = Field(default_factory=list)


def recognizable_provider(key: str) -> Provider | None:
    if key.startswith("sk-ant-"):
        return "anthropic"
    if key.startswith("sk-or-v1-"):
        return "openrouter"
    if key.startswith(("sk-proj-", "sk-svcacct-")):
        return "openai"
    if key.startswith("AIza"):
        return "gemini"
    return None


def _model_option(item: dict, provider: Provider | None, key: str) -> ModelOption | None:
    if provider == "gemini":
        if "generateContent" not in (item.get("supportedGenerationMethods") or []):
            return None
        value = item.get("name")
        model = value.removeprefix("models/") if isinstance(value, str) else ""
        label = item.get("displayName")
    else:
        model = item.get("id")
        label = item.get("display_name") or item.get("name")
    if not isinstance(model, str) or len(model) > 180 or not MODEL_ID_PATTERN.fullmatch(model):
        return None
    if any(part in ("", ".", "..") for part in model.split("/")):
        return None
    if provider == "openai" and (
        not model.startswith(("gpt-", "chatgpt-", "o1", "o3", "o4", "ft:gpt-"))
        or any(part in model for part in ("-audio", "-realtime", "-transcribe", "-tts", "-image", "-codex", "-deep-research"))
    ):
        return None
    capabilities = item.get("capabilities")
    if isinstance(capabilities, dict) and capabilities.get("completion_chat") is False:
        return None
    architecture = item.get("architecture")
    if isinstance(architecture, dict):
        outputs = architecture.get("output_modalities")
        if isinstance(outputs, list) and "text" not in outputs:
            return None
    label = label[:180] if isinstance(label, str) and label.strip() else model
    if key and (key in model or key in label):
        return None
    inputs = item.get("input_modalities")
    if isinstance(architecture, dict):
        inputs = architecture.get("input_modalities", inputs)
    hint = "image" in inputs if isinstance(inputs, list) and inputs else None
    if hint is None and isinstance(capabilities, dict):
        flag = capabilities.get("vision", capabilities.get("image_input"))
        if isinstance(flag, bool):
            hint = flag
    return ModelOption(id=model, label=label, image_input=hint)


async def list_catalog(
    client: httpx.AsyncClient, endpoint: str, provider: Provider | None, key: str,
) -> list[ModelOption]:
    path = "/models"
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    params: dict[str, str] = {}
    if provider == "gemini":
        headers = {"x-goog-api-key": key}
        params["pageSize"] = "100"
    elif provider == "anthropic":
        path = "/v1/models"
        headers = {"x-api-key": key, "anthropic-version": "2023-06-01"}
        params["limit"] = "100"
    elif provider == "openrouter":
        path = "/models/user"

    options: dict[str, ModelOption] = {}
    while True:
        response = await client.get(endpoint + path, headers=headers, params=params)
        response.raise_for_status()
        body = response.json()
        items = body.get("models" if provider == "gemini" else "data") if isinstance(body, dict) else body
        if not isinstance(items, list):
            raise ValueError("Unexpected model catalog.")
        for item in items:
            option = _model_option(item, provider, key) if isinstance(item, dict) else None
            if option:
                options[option.id] = option
        if provider == "gemini":
            cursor_param, cursor = "pageToken", body.get("nextPageToken")
        elif provider == "anthropic":
            cursor_param, cursor = "after_id", body.get("last_id") if body.get("has_more") else None
        else:
            break
        if not isinstance(cursor, str) or not cursor or cursor == params.get(cursor_param):
            break
        params[cursor_param] = cursor
    return sorted(options.values(), key=lambda option: (option.label.casefold(), option.id))
