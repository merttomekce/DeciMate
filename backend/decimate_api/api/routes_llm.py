from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from ..llm.litellm_client import model_capabilities, probe
from ..llm.netguard import check_url
from ..llm.providers import CLOUD_PROVIDERS, litellm_model_name
from ..llm.sessions import BrowserSession, LLMConfig
from ..services.errors import DomainError
from ..services.runs import AppServices
from .deps import Identity, identity, services
from .schemas import LLMConfigIn, LLMStatusOut

router = APIRouter(prefix="/api/v1/llm", tags=["llm"])


def _capability_warnings(cfg: LLMConfig, caps: dict[str, Any]) -> list[str]:
    warnings: list[str] = []
    if not caps.get("known_to_litellm"):
        warnings.append(
            f"Capabilities for '{cfg.model}' are unknown to LiteLLM; run Test Connection to verify JSON output."
        )
    else:
        if caps.get("tool_calling") is False:
            warnings.append("This model reports no tool-calling support.")
        if caps.get("structured_output") is False:
            warnings.append("This model reports no native structured-output support; JSON prompt fallback will be used.")
    return warnings


def _status(sess: BrowserSession, svc: AppServices) -> LLMStatusOut:
    h = sess.handle
    if h is None or h.revoked:
        return LLMStatusOut(connected=False)
    cfg = h.config
    caps = model_capabilities(cfg.litellm_model)
    remaining = max(0, int(svc.sessions.ttl - (svc.sessions._clock() - sess.last_seen)))
    pub = cfg.public()
    return LLMStatusOut(
        connected=True,
        mode=pub["mode"],
        provider=pub["provider"],
        model=pub["model"],
        base_url=pub["base_url"],
        has_api_key=pub["has_api_key"],
        capabilities=caps,
        warnings=_capability_warnings(cfg, caps),
        session_expires_in_seconds=remaining,
    )


@router.get("/providers")
def list_providers() -> dict[str, Any]:
    return {
        "cloud": [
            {"id": p.id, "name": p.name, "example_model": p.example_model}
            for p in CLOUD_PROVIDERS.values()
        ],
        "local": {
            "description": "Any OpenAI-compatible HTTP endpoint reachable from the backend (Ollama, LM Studio, oMLX, vLLM).",
            "example_base_url": "http://localhost:11434/v1",
            "example_model": "qwen2.5:14b",
        },
    }


@router.get("", response_model=LLMStatusOut)
def get_llm_status(ident: Identity = Depends(identity), svc: AppServices = Depends(services)) -> LLMStatusOut:
    return _status(ident.session, svc)


@router.put("", response_model=LLMStatusOut)
def configure_llm(
    body: LLMConfigIn,
    ident: Identity = Depends(identity),
    svc: AppServices = Depends(services),
) -> LLMStatusOut:
    model = body.model.strip()
    if not model:
        raise DomainError("Model ID is required.", 422, "model_required")
    if body.mode == "local":
        if not body.base_url or not body.base_url.strip():
            raise DomainError("base_url is required for local endpoints.", 422, "base_url_required")
        base_url = check_url(body.base_url.strip(), svc.settings.allow_private_llm_endpoints).rstrip("/")
        cfg = LLMConfig(
            mode="local",
            model=model,
            litellm_model=litellm_model_name("local", None, model),
            base_url=base_url,
            api_key=(body.api_key.strip() if body.api_key else None) or None,
        )
    else:
        provider = (body.provider or "").strip().lower()
        if provider not in CLOUD_PROVIDERS:
            raise DomainError(f"Unsupported cloud provider '{body.provider}'.", 422, "unsupported_provider")
        api_key = (body.api_key or "").strip()
        if not api_key:
            raise DomainError("API key is required for cloud providers.", 422, "api_key_required")
        cfg = LLMConfig(
            mode="cloud",
            provider=provider,
            model=model,
            litellm_model=litellm_model_name("cloud", provider, model),
            api_key=api_key,
        )
    svc.sessions.set_llm(ident.session, svc.make_handle(cfg))
    return _status(ident.session, svc)


@router.post("/test")
async def test_llm_connection(ident: Identity = Depends(identity)) -> dict[str, Any]:
    h = ident.session.handle
    if h is None or h.revoked:
        raise DomainError("No LLM is configured for this session.", 409, "llm_not_configured")
    result = await probe(h.client())
    caps = model_capabilities(h.config.litellm_model)
    return {**result, "capabilities": caps}


@router.delete("", response_model=LLMStatusOut)
def disconnect_llm(ident: Identity = Depends(identity), svc: AppServices = Depends(services)) -> LLMStatusOut:
    svc.sessions.clear_llm(ident.session)
    return LLMStatusOut(connected=False)
