import { useEffect, useId, useRef, useState } from "react";

import {
  cloudProviders, connectModel, disconnectModel, discoverModels, listModelProfiles,
  providerLabel, removeModelProfile, saveModelProfile, testModelSession,
  type ModelCatalog, type ModelInput, type ModelProfile, type ModelStatus, type Provider,
} from "./agentModel";
import type { useModelConnection } from "./useModelConnection";

function presetId(preset: ModelProfile) {
  return JSON.stringify([preset.mode, preset.mode === "local" ? preset.base_url : preset.provider, preset.model]);
}

export function ModelConnectionPanel({ canSaveProfiles, connection }: {
  canSaveProfiles: boolean;
  connection: ReturnType<typeof useModelConnection>;
}) {
  const { model: status, modelError, retryModelStatus, updateModelStatus } = connection;
  const id = useId();
  const setup = useRef<HTMLFormElement>(null);
  const [mode, setMode] = useState<"cloud" | "local">("local");
  const [providerHint, setProviderHint] = useState<Provider>();
  const [baseUrl, setBaseUrl] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [modelId, setModelId] = useState("");
  const [modelQuery, setModelQuery] = useState("");
  const [selected, setSelected] = useState<ModelProfile | null>(null);
  const [profiles, setProfiles] = useState<ModelProfile[]>([]);
  const [loadingProfiles, setLoadingProfiles] = useState(canSaveProfiles);
  const [catalog, setCatalog] = useState<ModelCatalog | null>(null);
  const [catalogError, setCatalogError] = useState("");
  const [catalogAttempt, setCatalogAttempt] = useState(0);
  const [lookingUp, setLookingUp] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  function usePreset(profile: ModelProfile) {
    setSelected(profile);
    setMode(profile.mode);
    if (profile.mode === "local") setBaseUrl(profile.base_url);
    setModelId(profile.model ?? "");
    setApiKey("");
    setProviderHint(undefined);
    setModelQuery("");
    setCatalog(null);
    setCatalogError("");
    setError("");
    setMessage("");
    setCatalogAttempt((attempt) => attempt + 1);
  }

  useEffect(() => {
    if (!canSaveProfiles) return;
    const controller = new AbortController();
    void listModelProfiles(controller.signal).then((saved) => {
      if (controller.signal.aborted) return;
      setProfiles(saved);
      if (saved[0]) usePreset(saved[0]);
    }).catch((problem: unknown) => {
      if (!controller.signal.aborted) setError(problem instanceof Error ? problem.message : "Could not load saved presets.");
    }).finally(() => {
      if (!controller.signal.aborted) setLoadingProfiles(false);
    });
    return () => controller.abort();
  }, [canSaveProfiles]);

  const targetUrl = baseUrl.trim();
  const key = apiKey.trim();
  const sessionProvider = selected?.mode === "cloud" && status?.connected && status.has_api_key
    && selected.provider === status.provider ? selected.provider : undefined;
  const readyToDiscover = mode === "local" ? /^https?:\/\/[^/\s]+/i.test(targetUrl) : !!(key || sessionProvider);

  useEffect(() => {
    setCatalog(null);
    setCatalogError("");
    setLookingUp(readyToDiscover);
    if (!readyToDiscover) return;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      const request = mode === "local"
        ? discoverModels({ mode, base_url: targetUrl, api_key: key || null }, controller.signal)
        : discoverModels({ mode, api_key: key || null, provider: key ? providerHint : sessionProvider }, controller.signal);
      void request.then((result) => {
        if (controller.signal.aborted) return;
        setCatalog(result);
        setModelId((previous) => result.models.some((model) => model.id === previous) ||
          (result.needs_provider || !result.models.length) ? previous : result.models.length === 1 ? result.models[0].id : "");
      }).catch((problem: unknown) => {
        if (!controller.signal.aborted) setCatalogError(problem instanceof Error ? problem.message : "Could not load models.");
      }).finally(() => {
        if (!controller.signal.aborted) setLookingUp(false);
      });
    }, 450);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [mode, targetUrl, key, providerHint, readyToDiscover, sessionProvider, catalogAttempt]);

  async function apply(action: () => Promise<ModelStatus>, notice: string) {
    setError("");
    setMessage("");
    setBusy(true);
    try {
      const next = await action();
      updateModelStatus(next);
      setMessage(notice);
      return next;
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "Model connection failed.");
      return null;
    } finally {
      setBusy(false);
    }
  }

  async function connect(input: ModelInput) {
    setError("");
    setMessage("");
    setBusy(true);
    try {
      const next = await connectModel(input, canSaveProfiles);
      updateModelStatus(next);
      setApiKey("");
      setProviderHint(undefined);
      setMessage(canSaveProfiles ? "Connected and saved to your account." : "Connected for this session.");
      if (canSaveProfiles) {
        const saved = await listModelProfiles();
        setProfiles(saved);
        if (saved[0]) {
          setSelected(saved[0]);
          if (saved[0].mode === "local") setBaseUrl(saved[0].base_url);
        }
      }
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "Model connection failed.");
    } finally {
      setBusy(false);
    }
  }

  async function savePreset(profile: ModelProfile) {
    setError("");
    setMessage("");
    setBusy(true);
    try {
      const saved = await saveModelProfile(profile);
      setProfiles(saved);
      setSelected(saved[0] ?? null);
      setMessage("Preset saved to your account.");
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "Could not save preset.");
    } finally {
      setBusy(false);
    }
  }

  async function remove(profile: ModelProfile) {
    setError("");
    setMessage("");
    setBusy(true);
    try {
      setProfiles(await removeModelProfile(profile));
      if (selected && presetId(profile) === presetId(selected)) setSelected(null);
      setMessage("Preset removed.");
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "Could not remove preset.");
    } finally {
      setBusy(false);
    }
  }

  function chooseMode(next: "local" | "cloud") {
    if (next === mode) return;
    setMode(next);
    setSelected(null);
    setApiKey("");
    setProviderHint(undefined);
    setModelId("");
    setModelQuery("");
    setCatalog(null);
  }

  const provider = catalog?.provider;
  const models = catalog?.models ?? [];
  const query = modelQuery.trim().toLowerCase();
  const visibleModels = models.filter((model) => `${model.label} ${model.id}`.toLowerCase().includes(query));
  const listed = !lookingUp && models.some((model) => model.id === modelId);
  const draftProfile: ModelProfile | null = !listed ? null
    : mode === "local" ? { mode, base_url: targetUrl, model: modelId }
    : provider ? { mode, provider, model: modelId } : null;
  const canConnect = !!draftProfile && (draftProfile.mode === "local" || !!(key || sessionProvider));
  const connectedTarget = status?.mode === "cloud" ? providerLabel(status.provider) : "Local endpoint";

  return (
    <section className="panel model-connection" aria-labelledby={id + "-title"}>
      <div className="section-head">
        <h2 id={id + "-title"}>Model connection</h2>
        <span className="workspace-label">{status?.connected ? "Connected" : status ? "Disconnected" : modelError ? "Status unavailable" : "Checking status…"}</span>
      </div>
      {modelError && <div className="error model-status-error">
        <p role="alert">{modelError}</p>
        <button type="button" onClick={retryModelStatus}>Check again</button>
      </div>}
      {status?.connected && <div className="model-active-row">
        <p><strong>{status.model}</strong><span>{connectedTarget}{status.has_api_key ? " · Session key active" : ""}</span></p>
        <div className="actions">
          <button type="button" disabled={busy} onClick={() => void apply(testModelSession, "Connection verified.")}>Test</button>
          <button type="button" disabled={busy} onClick={() => void apply(disconnectModel, "Disconnected.").then((next) => {
            if (next) setCatalogAttempt((attempt) => attempt + 1);
          })}>Disconnect</button>
        </div>
      </div>}
      <form ref={setup} className="model-setup" onSubmit={(event) => {
        event.preventDefault();
        if (!draftProfile || !canConnect || busy) return;
        void connect({ ...draftProfile, api_key: key || null });
      }}>
        <fieldset className="model-mode-field" disabled={busy || loadingProfiles}>
          <legend>Where does your model run?</legend>
          <div className="model-mode-grid">
            <label className="model-radio-card">
              <input type="radio" name={id + "-mode"} checked={mode === "local"} onChange={() => chooseMode("local")} />
              <span><strong>Local</strong><small>Connect to an OpenAI-compatible endpoint.</small></span>
            </label>
            <label className="model-radio-card">
              <input type="radio" name={id + "-mode"} checked={mode === "cloud"} onChange={() => chooseMode("cloud")} />
              <span><strong>Cloud</strong><small>Bring your own provider API key.</small></span>
            </label>
          </div>
        </fieldset>
        <fieldset className="model-fields" disabled={busy || loadingProfiles}>
          {mode === "local" && <label>Endpoint URL
            <input type="url" value={baseUrl} placeholder="http://127.0.0.1:11434"
              maxLength={512} onChange={(event) => {
                setBaseUrl(event.target.value);
                setSelected(null);
                setModelId("");
                setCatalog(null);
              }} />
          </label>}
          <label>{mode === "local" ? "API key (if required by endpoint)" : "Provider API key"}
            <input type="password" value={apiKey} autoComplete="off" maxLength={4096}
              placeholder={mode === "cloud" && sessionProvider ? "Using active session key" : undefined}
              onChange={(event) => {
                setApiKey(event.target.value);
                setProviderHint(undefined);
                setCatalog(null);
                setCatalogError("");
              }} />
          </label>
          <p className="muted model-key-note">API keys are kept for the active session. Presets save the connection details and model.</p>
          {mode === "cloud" && catalog?.needs_provider && <fieldset className="model-provider-field">
            <legend>Which provider issued this key?</legend>
            <div className="model-provider-options">
              {cloudProviders.map(([value, label]) => <label className="model-radio-card" key={value}>
                <input type="radio" name={id + "-provider"} onChange={() => setProviderHint(value)} checked={providerHint === value} />
                <span>{label}</span>
              </label>)}
            </div>
          </fieldset>}
          {lookingUp && <p className="muted" role="status">Looking for available models…</p>}
          {catalogError && <div className="model-catalog-feedback">
            <p role="alert" className="error">{catalogError}</p>
            <button type="button" onClick={() => setCatalogAttempt((attempt) => attempt + 1)}>Retry discovery</button>
          </div>}
          {catalog && !catalog.needs_provider && models.length === 0 && <p role="status">This endpoint returned no supported models.</p>}
          {models.length > 0 && <fieldset className="model-picker">
            <legend>{provider ? `${providerLabel(provider)} models` : "Models on this endpoint"} <span className="muted">({models.length})</span></legend>
            {models.length > 5 && <label>Filter models
              <input type="search" value={modelQuery} onChange={(event) => setModelQuery(event.target.value)} placeholder="Search by name" />
            </label>}
            <div className="model-options">
              {visibleModels.map((model) => <label className="model-radio-card" key={model.id}>
                <input type="radio" name={id + "-model"} checked={model.id === modelId} onChange={() => setModelId(model.id)} />
                <span>{model.label}{model.label !== model.id && <small>{model.id}</small>}</span>
              </label>)}
              {!visibleModels.length && <p className="muted">No matching models.</p>}
            </div>
            {modelId && <p className="muted model-selection">Selected <strong>{modelId}</strong></p>}
          </fieldset>}
          {!catalog && !lookingUp && modelId && <p className="muted model-selection">Preset model <strong>{modelId}</strong></p>}
          <div className="actions">
            <button className="primary" disabled={!canConnect || busy}>
              {busy ? "Working…" : canSaveProfiles ? "Connect and save" : "Connect"}
            </button>
            {canSaveProfiles && <button type="button" disabled={!draftProfile || busy}
              onClick={() => { if (draftProfile) void savePreset(draftProfile); }}>Save preset</button>}
          </div>
        </fieldset>
      </form>
      {message && <p role="status" className="notice">{message}</p>}
      {error && <p role="alert" className="error">{error}</p>}
      {canSaveProfiles && <section className="model-presets" aria-labelledby={id + "-presets"}>
        <h3 id={id + "-presets"}>Saved connections</h3>
        {loadingProfiles ? <p role="status" className="muted">Loading your presets…</p>
          : profiles.length === 0 ? <p className="muted">Connected models will appear here.</p>
          : <ul>
            {profiles.map((profile) => {
              const active = !!selected && presetId(profile) === presetId(selected);
              return <li key={presetId(profile)} className={active ? "model-preset selected" : "model-preset"}>
                <button type="button" className="model-preset-open" disabled={busy} aria-pressed={active}
                  onClick={() => {
                    usePreset(profile);
                    setup.current?.scrollIntoView({ block: "start" });
                  }}>
                  <small>{profile.mode === "local" ? "Local" : "Cloud"}</small>
                  <strong>{profile.model ?? "Choose a model"}</strong>
                  <span>{profile.mode === "local" ? profile.base_url : providerLabel(profile.provider)}</span>
                </button>
                <button type="button" className="model-preset-remove" disabled={busy}
                  aria-label={`Remove ${profile.model ?? "model"} preset`} onClick={() => void remove(profile)}>Remove</button>
              </li>;
            })}
          </ul>}
      </section>}
    </section>
  );
}
