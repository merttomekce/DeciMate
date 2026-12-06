import { useEffect, useId, useRef, useState } from "react";

import {
  cloudProviders, connectModel, defaultCloudModels, disconnectModel, getModelStatus, listModelProfiles,
  providerLabel, providerModelSuggestions, removeModelProfile, saveModelProfile, testModelSession,
  type ModelProfile, type ModelStatus,
} from "./agentModel";

export function ModelConnectionPanel({ status, onStatus, canSaveProfiles }: {
  status: ModelStatus | null;
  onStatus: (value: ModelStatus) => void;
  canSaveProfiles: boolean;
}) {
  const [mode, setMode] = useState<"cloud" | "local">("local");
  const [provider, setProvider] = useState<(typeof cloudProviders)[number][0]>("openai");
  const [baseUrl, setBaseUrl] = useState("");
  const [modelId, setModelId] = useState("");
  const [profiles, setProfiles] = useState<ModelProfile[] | null>(null);
  const [profileIndex, setProfileIndex] = useState("");
  const [profileMessage, setProfileMessage] = useState("");
  const [loadingProfiles, setLoadingProfiles] = useState(canSaveProfiles);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const keyInput = useRef<HTMLInputElement>(null);
  const suggestionsId = useId();

  function loadProfile(profile: ModelProfile) {
    setMode(profile.mode);
    setModelId(profile.model ?? "");
    if (profile.mode === "local") setBaseUrl(profile.base_url);
    else setProvider(profile.provider);
    if (keyInput.current) keyInput.current.value = "";
  }

  useEffect(() => {
    if (!canSaveProfiles) return;
    const controller = new AbortController();
    void listModelProfiles(controller.signal).then((saved) => {
      if (controller.signal.aborted) return;
      setProfiles(saved);
      if (saved[0]) {
        loadProfile(saved[0]);
        setProfileIndex("0");
      }
    }).catch((problem: unknown) => {
      if (!controller.signal.aborted) {
        setError(problem instanceof Error ? problem.message : "Could not load saved model settings.");
      }
    }).finally(() => {
      if (!controller.signal.aborted) setLoadingProfiles(false);
    });
    return () => controller.abort();
  }, [canSaveProfiles]);

  useEffect(() => {
    const controller = new AbortController();
    void getModelStatus(controller.signal).then(onStatus).catch((problem: unknown) => {
      if (!controller.signal.aborted) {
        setError(problem instanceof Error ? problem.message : "Could not check the model connection.");
      }
    });
    return () => controller.abort();
  }, [onStatus]);

  useEffect(() => {
    if (!status?.expires_at) return;
    const controller = new AbortController();
    const delay = Math.max(0, new Date(status.expires_at).getTime() - Date.now()) + 250;
    const timer = window.setTimeout(() => {
      void getModelStatus(controller.signal).then(onStatus).catch(() => {
        if (!controller.signal.aborted) onStatus({ connected: false });
      });
    }, delay);
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [onStatus, status?.expires_at]);

  async function apply(action: () => Promise<ModelStatus>, successNotice?: string | ((next: ModelStatus) => string)) {
    setError("");
    setProfileMessage("");
    setBusy(true);
    try {
      const next = await action();
      onStatus(next);
      if (successNotice) setProfileMessage(typeof successNotice === "function" ? successNotice(next) : successNotice);
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "Model connection failed.");
    } finally {
      setBusy(false);
    }
  }

  function settings(): ModelProfile {
    const trimmed = modelId.trim();
    return mode === "local"
      ? { mode, model: trimmed || null, base_url: baseUrl.trim() }
      : { mode, model: trimmed || null, provider };
  }

  async function saveSettings() {
    setError("");
    setProfileMessage("");
    setBusy(true);
    try {
      const saved = await saveModelProfile(settings());
      setProfiles(saved);
      setProfileIndex("0");
      setProfileMessage("Connection settings saved to your account (API keys remain session-only).");
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "Could not save connection settings.");
    } finally {
      setBusy(false);
    }
  }

  async function removeSelectedPreset() {
    const selected = profileIndex !== "" ? profiles?.[Number(profileIndex)] : undefined;
    if (!selected) return;
    setError("");
    setProfileMessage("");
    setBusy(true);
    try {
      const saved = await removeModelProfile(selected);
      setProfiles(saved);
      setProfileIndex("");
      setProfileMessage("Removed saved model preset.");
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "Could not remove saved preset.");
    } finally {
      setBusy(false);
    }
  }

  const suggestions = mode === "cloud" ? providerModelSuggestions[provider] : [];
  const connectedProviderText = status?.mode === "cloud" ? providerLabel(status.provider) : "Local endpoint";

  return (
    <details className="panel model-connection">
      <summary>
        Model connection <span className="muted">· {status?.connected ? `${connectedProviderText} · ${status.model}` : "Optional"}</span>
      </summary>
      <p className="muted">
        Connect a model to draft briefs, classify scraped specs, and explain decisions. API keys remain in session memory only and are never saved or echoed back.
      </p>
      {status?.connected && (
        <div className="section-head model-session-active">
          <div>
            <p>
              <strong>{status.model}</strong> · {connectedProviderText}
              {status.has_api_key && <> · <span className="state active" aria-label="API key stored in session">Key: ••••••••</span></>}
              {status.expires_at && <small> · Expires {new Date(status.expires_at).toLocaleTimeString()}</small>}
            </p>
          </div>
          <div className="actions">
            <button
              type="button"
              disabled={busy}
              onClick={() => void apply(testModelSession, `Connection verified for ${connectedProviderText} (${status.model}).`)}
            >
              Test connection
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => void apply(disconnectModel, "Disconnected and cleared session API key.")}
            >
              Remove key
            </button>
          </div>
        </div>
      )}
      <form onSubmit={(event) => {
        event.preventDefault();
        const profile = settings();
        const key = keyInput.current?.value.trim() ?? "";
        if (keyInput.current) keyInput.current.value = "";
        void apply(
          () => connectModel(profile.mode === "local"
            ? { ...profile, api_key: key || null }
            : { ...profile, api_key: key }),
          (next) => {
            const label = next.mode === "cloud" ? `${providerLabel(next.provider)} (${next.model})` : `Local endpoint (${next.model})`;
            return `${status?.connected ? "Updated" : "Connected"} and verified ${label}.`;
          },
        );
      }}>
        <fieldset disabled={busy || loadingProfiles}>
          {!!profiles?.length && (
            <div className="model-preset-row">
              <label>Saved settings
                <select value={profileIndex} onChange={(event) => {
                  const index = event.target.value;
                  setProfileIndex(index);
                  setProfileMessage("");
                  setError("");
                  if (index) loadProfile(profiles[Number(index)]);
                }}>
                  <option value="">Choose saved settings</option>
                  {profiles.map((profile, index) => <option value={index} key={index}>
                    {profile.model ?? "Auto"} · {profile.mode === "local" ? profile.base_url : providerLabel(profile.provider)}
                  </option>)}
                </select>
              </label>
              {canSaveProfiles && profileIndex !== "" && (
                <button type="button" onClick={() => void removeSelectedPreset()}>Remove preset</button>
              )}
            </div>
          )}
          <div className="fields">
            <label>Connection type
              <select value={mode} onChange={(event) => setMode(event.target.value === "cloud" ? "cloud" : "local")}>
                <option value="local">Local endpoint</option><option value="cloud">Cloud · Bring your own key</option>
              </select>
            </label>
            {mode === "cloud" ? (
              <label>Provider<select value={provider} onChange={(event) => {
                const selected = cloudProviders.find(([name]) => name === event.target.value);
                if (selected) setProvider(selected[0]);
              }}>{cloudProviders.map(([name, label]) =>
                <option value={name} key={name}>{label}</option>,
              )}</select></label>
            ) : <label>OpenAI-compatible base URL
              <input type="url" value={baseUrl} onChange={(event) => setBaseUrl(event.target.value)}
                placeholder="http://127.0.0.1:11434/v1" required />
            </label>}
            <label>Model ID (optional)
              <input
                value={modelId}
                onChange={(event) => setModelId(event.target.value)}
                list={suggestions.length ? suggestionsId : undefined}
                placeholder={mode === "cloud" ? `Auto (${defaultCloudModels[provider]})` : "Auto-detect from endpoint"}
                maxLength={180}
                autoComplete="off"
              />
              {suggestions.length > 0 && (
                <>
                  <datalist id={suggestionsId}>
                    {suggestions.map((item) => <option key={item} value={item} />)}
                  </datalist>
                  <div className="model-suggestions" role="group" aria-label="Suggested model IDs">
                    {suggestions.map((item) => (
                      <button
                        key={item}
                        type="button"
                        className="model-chip"
                        aria-pressed={modelId.trim() === item}
                        onClick={() => setModelId(modelId.trim() === item ? "" : item)}
                      >
                        {item}
                      </button>
                    ))}
                  </div>
                </>
              )}
            </label>
            <label>{mode === "cloud" ? (status?.connected && status.has_api_key ? "API key (enter new key to update)" : "API key") : "API key (optional)"}
              <input
                key={mode}
                ref={keyInput}
                type="password"
                autoComplete="off"
                placeholder={status?.connected && status.has_api_key ? "•••••••• (session key active)" : undefined}
                maxLength={4096}
                required={mode === "cloud"}
              />
            </label>
          </div>
          <div className="actions">
            <button className="primary">{status?.connected ? "Update and test" : "Connect and test"}</button>
            {canSaveProfiles && <button type="button" disabled={mode === "local" && !baseUrl.trim()}
              onClick={() => void saveSettings()}>Save settings</button>}
          </div>
        </fieldset>
      </form>
      {profileMessage && <p role="status" className="notice">{profileMessage}</p>}
      {error && <p role="alert" className="error">{error}</p>}
    </details>
  );
}
