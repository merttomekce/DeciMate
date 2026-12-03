import { useEffect, useRef, useState } from "react";

import {
  cloudProviders, connectModel, disconnectModel, getModelStatus, listModelProfiles, saveModelProfile,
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

  function loadProfile(profile: ModelProfile) {
    setMode(profile.mode);
    setModelId(profile.model);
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

  async function apply(action: () => Promise<ModelStatus>) {
    setError("");
    setProfileMessage("");
    setBusy(true);
    try {
      onStatus(await action());
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "Model connection failed.");
    } finally {
      setBusy(false);
    }
  }

  function settings(): ModelProfile {
    return mode === "local"
      ? { mode, model: modelId.trim(), base_url: baseUrl.trim() }
      : { mode, model: modelId.trim(), provider };
  }

  async function saveSettings() {
    setError("");
    setProfileMessage("");
    setBusy(true);
    try {
      const saved = await saveModelProfile(settings());
      setProfiles(saved);
      setProfileIndex("0");
      setProfileMessage("Connection settings saved to your account.");
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "Could not save connection settings.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <details className="panel model-connection">
      <summary>Model connection <span className="muted">· {status?.connected ? status.model : "Optional"}</span></summary>
      <p className="muted">Connect a model to draft briefs, research sources and explain decisions in new sessions. API keys expire with the model session.</p>
      {status?.connected && (
        <div className="section-head">
          <p>
            <strong>{status.model}</strong> · {status.mode === "cloud" ? status.provider : "Local endpoint"}
            {status.expires_at && <small> · Expires {new Date(status.expires_at).toLocaleTimeString()}</small>}
          </p>
          <button type="button" disabled={busy} onClick={() => void apply(disconnectModel)}>Disconnect</button>
        </div>
      )}
      <form onSubmit={(event) => {
        event.preventDefault();
        const profile = settings();
        const key = keyInput.current?.value.trim() ?? "";
        if (keyInput.current) keyInput.current.value = "";
        void apply(() => connectModel(profile.mode === "local"
          ? { ...profile, api_key: key || null }
          : { ...profile, api_key: key }));
      }}>
        <fieldset disabled={busy || loadingProfiles}>
          {!!profiles?.length && <label>Saved settings
            <select value={profileIndex} onChange={(event) => {
              const index = event.target.value;
              setProfileIndex(index);
              setProfileMessage("");
              setError("");
              if (index) loadProfile(profiles[Number(index)]);
            }}>
              <option value="">Choose saved settings</option>
              {profiles.map((profile, index) => <option value={index} key={index}>
                {profile.model} · {profile.mode === "local" ? profile.base_url : profile.provider}
              </option>)}
            </select>
          </label>}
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
            <label>Model ID<input value={modelId} onChange={(event) => setModelId(event.target.value)}
              maxLength={180} autoComplete="off" required /></label>
            <label>{mode === "cloud" ? "API key" : "API key (optional)"}
              <input key={mode} ref={keyInput} type="password" autoComplete="off" maxLength={4096} required={mode === "cloud"} />
            </label>
          </div>
          <div className="actions">
            <button className="primary">Connect and test</button>
            {canSaveProfiles && <button type="button" disabled={!modelId.trim() || (mode === "local" && !baseUrl.trim())}
              onClick={() => void saveSettings()}>Save settings</button>}
          </div>
        </fieldset>
      </form>
      {profileMessage && <p role="status">{profileMessage}</p>}
      {error && <p role="alert" className="error">{error}</p>}
    </details>
  );
}
