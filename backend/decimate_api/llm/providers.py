"""Provider catalogue and LiteLLM model-name mapping."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Provider:
    id: str
    name: str
    prefix: str  # LiteLLM provider prefix
    example_model: str


CLOUD_PROVIDERS: dict[str, Provider] = {
    p.id: p
    for p in [
        Provider("openai", "OpenAI", "openai", "gpt-4o-mini"),
        Provider("anthropic", "Anthropic", "anthropic", "claude-3-5-haiku-latest"),
        Provider("gemini", "Google Gemini", "gemini", "gemini-2.0-flash"),
        Provider("xai", "xAI", "xai", "grok-3-mini"),
        Provider("openrouter", "OpenRouter", "openrouter", "openai/gpt-4o-mini"),
        Provider("deepseek", "DeepSeek", "deepseek", "deepseek-chat"),
        Provider("mistral", "Mistral AI", "mistral", "mistral-small-latest"),
        Provider("groq", "Groq", "groq", "llama-3.3-70b-versatile"),
        Provider("together_ai", "Together AI", "together_ai", "meta-llama/Llama-3.3-70B-Instruct-Turbo"),
        Provider("moonshot", "Moonshot", "moonshot", "moonshot-v1-8k"),
    ]
}


def litellm_model_name(mode: str, provider: str | None, model: str) -> str:
    """Local endpoints are addressed as OpenAI-compatible; cloud models get the provider prefix."""
    if mode == "local":
        return model if model.startswith("openai/") else f"openai/{model}"
    p = CLOUD_PROVIDERS[provider or ""]
    return model if model.startswith(f"{p.prefix}/") else f"{p.prefix}/{model}"
