import { useEffect, useState } from "react";
import { api, ApiError } from "../api/client";
import type { LLMProviderInfo, LLMStatus } from "../api/types";

interface Props {
  status: LLMStatus | null;
  onChanged: (next: LLMStatus) => void;
}

const DEFAULT_PROVIDERS: LLMProviderInfo[] = [
  { id: "openai", name: "OpenAI", example_model: "gpt-4o-mini" },
  { id: "anthropic", name: "Anthropic", example_model: "claude-3-5-haiku-latest" },
  { id: "gemini", name: "Google Gemini", example_model: "gemini-2.0-flash" },
  { id: "xai", name: "xAI", example_model: "grok-3-mini" },
  { id: "openrouter", name: "OpenRouter", example_model: "openai/gpt-4o-mini" },
  { id: "deepseek", name: "DeepSeek", example_model: "deepseek-chat" },
  { id: "mistral", name: "Mistral AI", example_model: "mistral-small-latest" },
  { id: "groq", name: "Groq", example_model: "llama-3.3-70b-versatile" },
  { id: "together_ai", name: "Together AI", example_model: "meta-llama/Llama-3.3-70B-Instruct-Turbo" },
  { id: "moonshot", name: "Moonshot", example_model: "moonshot-v1-8k" },
];

const MODEL_SUGGESTIONS: Record<string, string[]> = {
  mistral: ["mistral-small-latest", "mistral-medium-latest", "mistral-large-latest", "codestral-latest"],
};

function apiKeyPlaceholder(providerId: string): string {
  if (providerId === "mistral") return "Mistral AI API key";
  if (providerId === "openai" || providerId === "anthropic") return "sk-...";
  return "Enter API key";
}

export function LlmPanel({ status, onChanged }: Props) {
  const [providers, setProviders] = useState<LLMProviderInfo[]>(DEFAULT_PROVIDERS);
  const [mode, setMode] = useState<"local" | "cloud">("cloud");
  const [provider, setProvider] = useState("openai");
  const [model, setModel] = useState("gpt-4o-mini");
  const [baseUrl, setBaseUrl] = useState("http://localhost:11434/v1");
  const [apiKey, setApiKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    void api
      .listProviders()
      .then((res) => {
        if (res.cloud.length > 0) setProviders(res.cloud);
      })
      .catch(() => {});
  }, []);

  async function handleSave(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setFeedback(null);
    try {
      const next = await api.configureLlm(
        mode === "local"
          ? { mode: "local", model, base_url: baseUrl, api_key: apiKey || undefined }
          : { mode: "cloud", provider, model, api_key: apiKey },
      );
      setApiKey(""); // Never retain key in component state longer than submission
      onChanged(next);
      setFeedback("Connected (credentials kept in server session memory only).");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save LLM settings");
    } finally {
      setBusy(false);
    }
  }

  async function handleTest() {
    setBusy(true);
    setError(null);
    setFeedback(null);
    try {
      const res = await api.testLlm();
      if (res.reachable && res.json_output_works) {
        setFeedback(`Reachable (${res.latency_ms ?? "?"} ms), JSON output verified.`);
      } else {
        setError(res.error || "Model reachable check failed.");
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Connection test failed");
    } finally {
      setBusy(false);
    }
  }

  async function handleDisconnect() {
    setBusy(true);
    setError(null);
    setFeedback(null);
    try {
      const next = await api.disconnectLlm();
      onChanged(next);
      setFeedback("Disconnected and server session key cleared.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to disconnect");
    } finally {
      setBusy(false);
    }
  }

  const activeSuggestions = MODEL_SUGGESTIONS[provider] ?? [];

  return (
    <section className="card">
      <h2>Model Connection (Session-Only)</h2>
      <p className="muted">
        API keys are stored only in backend session memory via an HttpOnly cookie and never saved to disk or browser storage.
      </p>

      {status?.connected && (
        <div className="status-banner">
          <div>
            <strong>Connected:</strong> {status.mode} {status.provider ? `(${status.provider})` : ""} —{" "}
            <code>{status.model}</code>
            {status.base_url ? <span> @ <code>{status.base_url}</code></span> : null}
          </div>
          <div className="row gap-sm">
            <button type="button" onClick={handleTest} disabled={busy}>
              Test Connection
            </button>
            <button type="button" className="btn-secondary" onClick={handleDisconnect} disabled={busy}>
              Disconnect
            </button>
          </div>
        </div>
      )}

      {status?.warnings && status.warnings.length > 0 && (
        <ul className="warning-list">
          {status.warnings.map((w, i) => (
            <li key={i}>{w}</li>
          ))}
        </ul>
      )}

      <form onSubmit={handleSave} className="stack gap-sm">
        <div className="row gap-md">
          <label>
            <input type="radio" checked={mode === "cloud"} onChange={() => setMode("cloud")} /> Cloud BYOK
          </label>
          <label>
            <input type="radio" checked={mode === "local"} onChange={() => setMode("local")} /> Local / OpenAI-compatible
          </label>
        </div>

        {mode === "cloud" ? (
          <div className="grid-3">
            <label>
              Provider
              <select
                value={provider}
                onChange={(e) => {
                  const id = e.target.value;
                  setProvider(id);
                  const found = providers.find((p) => p.id === id);
                  if (found) setModel(found.example_model);
                }}
              >
                {providers.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Model ID
              <input
                value={model}
                list="cloud-model-suggestions"
                onChange={(e) => setModel(e.target.value)}
                required
              />
              <datalist id="cloud-model-suggestions">
                {activeSuggestions.map((m) => (
                  <option key={m} value={m} />
                ))}
              </datalist>
            </label>
            <label>
              API Key
              <input
                type="password"
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
                placeholder={apiKeyPlaceholder(provider)}
                autoComplete="off"
                required
              />
            </label>
          </div>
        ) : (
          <div className="grid-3">
            <label>
              Base URL (backend-reachable)
              <input value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} placeholder="http://localhost:11434/v1" required />
            </label>
            <label>
              Model ID
              <input value={model} onChange={(e) => setModel(e.target.value)} placeholder="qwen2.5:14b" required />
            </label>
            <label>
              API Key (optional)
              <input
                type="password"
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
                placeholder="optional"
                autoComplete="off"
              />
            </label>
          </div>
        )}

        <div>
          <button type="submit" disabled={busy}>
            {busy ? "Saving…" : "Save Session Model"}
          </button>
        </div>
      </form>

      {feedback && <p className="msg-ok">{feedback}</p>}
      {error && <p className="msg-err">{error}</p>}
    </section>
  );
}
