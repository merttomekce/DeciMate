import { useCallback, useEffect, useState } from "react";
import {
  adminApi,
  type AdminAdapterMeta,
  type AdminSource,
  type AdminSourceRun,
  type AdminSourceTestResult,
} from "../api/adminClient";
import { ApiError } from "../api/client";

function statusClass(st: string): string {
  if (st === "ok") return "badge-ok";
  if (st === "blocked" || st === "error" || st === "robots_blocked") return "badge-err";
  if (st === "credentials_missing" || st === "partial") return "badge-warn";
  return "";
}

export function SourcesManager() {
  const [sources, setSources] = useState<AdminSource[]>([]);
  const [adapters, setAdapters] = useState<AdminAdapterMeta[]>([]);
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const [testCat, setTestCat] = useState("tv");
  const [testResults, setTestResults] = useState<Record<string, AdminSourceTestResult["report"]>>({});
  const [runsBySource, setRunsBySource] = useState<Record<string, AdminSourceRun[]>>({});

  // Add form state
  const [showAdd, setShowAdd] = useState(false);
  const [newKey, setNewKey] = useState("");
  const [newName, setNewName] = useState("");
  const [newUrl, setNewUrl] = useState("https://");
  const [newAdapter, setNewAdapter] = useState("generic_structured");
  const [newCategories, setNewCategories] = useState("tv, laptop, phone, headphones");
  const [newConfigJson, setNewConfigJson] = useState(
    '{\n  "min_interval": 3.0,\n  "category_paths": {"tv": "/televizyon"}\n}',
  );
  const [newNotes, setNewNotes] = useState("");
  const [newEnabled, setNewEnabled] = useState(false);

  // Edit form state
  const [editing, setEditing] = useState<AdminSource | null>(null);
  const [editName, setEditName] = useState("");
  const [editUrl, setEditUrl] = useState("");
  const [editAdapter, setEditAdapter] = useState("");
  const [editCategories, setEditCategories] = useState("");
  const [editConfigJson, setEditConfigJson] = useState("{}");
  const [editNotes, setEditNotes] = useState("");
  const [clearCooldown, setClearCooldown] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await adminApi.listSources();
      setSources(res.sources);
      setAdapters(res.adapters);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load website sources.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  function startEdit(s: AdminSource) {
    setEditing(s);
    setEditName(s.name);
    setEditUrl(s.base_url);
    setEditAdapter(s.adapter);
    setEditCategories(s.categories.join(", "));
    setEditConfigJson(JSON.stringify(s.config ?? {}, null, 2));
    setEditNotes(s.notes ?? "");
    setClearCooldown(false);
  }

  async function toggleEnabled(s: AdminSource) {
    setBusyId(s.id);
    setError(null);
    try {
      const updated = await adminApi.updateSource(s.id, { enabled: !s.enabled });
      setSources((prev) => prev.map((x) => (x.id === s.id ? updated : x)));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update source.");
    } finally {
      setBusyId(null);
    }
  }

  async function runTest(s: AdminSource) {
    setBusyId(s.id);
    setError(null);
    try {
      const res = await adminApi.testSource(s.id, { category: testCat });
      setSources((prev) => prev.map((x) => (x.id === s.id ? res.source : x)));
      setTestResults((prev) => ({ ...prev, [s.id]: res.report }));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Source test request failed.");
    } finally {
      setBusyId(null);
    }
  }

  async function loadRuns(sourceId: string) {
    setBusyId(sourceId);
    setError(null);
    try {
      const runs = await adminApi.sourceRuns(sourceId);
      setRunsBySource((prev) => ({ ...prev, [sourceId]: runs }));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load source run logs.");
    } finally {
      setBusyId(null);
    }
  }

  async function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    let parsedCfg: Record<string, unknown> = {};
    try {
      parsedCfg = JSON.parse(newConfigJson || "{}");
    } catch {
      setError("Configuration must be valid JSON.");
      return;
    }
    setBusyId("create");
    try {
      await adminApi.createSource({
        key: newKey.trim(),
        name: newName.trim(),
        base_url: newUrl.trim(),
        adapter: newAdapter,
        enabled: newEnabled,
        categories: newCategories
          .split(",")
          .map((c) => c.trim())
          .filter(Boolean),
        config: parsedCfg,
        notes: newNotes.trim(),
      });
      setShowAdd(false);
      setNewKey("");
      setNewName("");
      setNewUrl("https://");
      setNewNotes("");
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not create website source.");
    } finally {
      setBusyId(null);
    }
  }

  async function handleSaveEdit(e: React.FormEvent) {
    e.preventDefault();
    if (!editing) return;
    setError(null);
    let parsedCfg: Record<string, unknown> = {};
    try {
      parsedCfg = JSON.parse(editConfigJson || "{}");
    } catch {
      setError("Configuration must be valid JSON.");
      return;
    }
    setBusyId(editing.id);
    try {
      const updated = await adminApi.updateSource(editing.id, {
        name: editName.trim(),
        base_url: editUrl.trim(),
        adapter: editAdapter,
        categories: editCategories
          .split(",")
          .map((c) => c.trim())
          .filter(Boolean),
        config: parsedCfg,
        notes: editNotes.trim(),
        clear_cooldown: clearCooldown,
      });
      setSources((prev) => prev.map((x) => (x.id === editing.id ? updated : x)));
      setEditing(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not update website source.");
    } finally {
      setBusyId(null);
    }
  }

  async function handleDelete(s: AdminSource) {
    if (!window.confirm(`Delete custom website source "${s.name}"?`)) return;
    setBusyId(s.id);
    setError(null);
    try {
      await adminApi.deleteSource(s.id);
      setSources((prev) => prev.filter((x) => x.id !== s.id));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not delete source.");
    } finally {
      setBusyId(null);
    }
  }

  return (
    <section className="stack gap-md mt-sm" aria-label="Website Sources Management">
      <div className="card row space-between wrap gap-sm">
        <div>
          <h2>Website Sources Management</h2>
          <p className="muted small">
            Manage automated discovery websites, adapters, category coverage, compliance health, and run pre-flight tests.
          </p>
        </div>
        <div className="row gap-sm wrap">
          <label className="row gap-xs small">
            Test category:
            <select value={testCat} onChange={(e) => setTestCat(e.target.value)}>
              <option value="tv">TV</option>
              <option value="laptop">Laptop</option>
              <option value="phone">Smartphone</option>
              <option value="headphones">Headphones</option>
            </select>
          </label>
          <button type="button" onClick={() => setShowAdd((v) => !v)}>
            {showAdd ? "Cancel New Source" : "+ Add Website Source"}
          </button>
          <button type="button" className="btn-secondary" onClick={() => void load()} disabled={loading}>
            Refresh
          </button>
        </div>
      </div>

      {error && <p className="msg-err">{error}</p>}

      {showAdd && (
        <form onSubmit={handleCreate} className="card stack gap-sm">
          <h3>Add New Website Source</h3>
          <div className="inspector-grid">
            <label className="stack gap-xs small">
              Source Key (lowercase slug)
              <input value={newKey} onChange={(e) => setNewKey(e.target.value)} placeholder="e.g. teknosa" required />
            </label>
            <label className="stack gap-xs small">
              Display Name
              <input value={newName} onChange={(e) => setNewName(e.target.value)} placeholder="e.g. Teknosa" required />
            </label>
            <label className="stack gap-xs small">
              Base URL
              <input value={newUrl} onChange={(e) => setNewUrl(e.target.value)} placeholder="https://www.teknosa.com" required />
            </label>
            <label className="stack gap-xs small">
              Adapter
              <select value={newAdapter} onChange={(e) => setNewAdapter(e.target.value)}>
                {adapters.map((a) => (
                  <option key={a.key} value={a.key}>
                    {a.name} ({a.access_method})
                  </option>
                ))}
              </select>
            </label>
          </div>
          <label className="stack gap-xs small">
            Supported Categories (comma-separated, or *)
            <input value={newCategories} onChange={(e) => setNewCategories(e.target.value)} />
          </label>
          <label className="stack gap-xs small">
            Adapter Configuration (JSON)
            <textarea rows={4} value={newConfigJson} onChange={(e) => setNewConfigJson(e.target.value)} />
          </label>
          <label className="stack gap-xs small">
            Notes / Robots &amp; Terms Compliance Notes
            <input value={newNotes} onChange={(e) => setNewNotes(e.target.value)} placeholder="Optional notes" />
          </label>
          <label className="row gap-xs small">
            <input type="checkbox" checked={newEnabled} onChange={(e) => setNewEnabled(e.target.checked)} />
            Enable immediately for automated product research (recommended to test first)
          </label>
          <div>
            <button type="submit" disabled={busyId === "create"}>
              {busyId === "create" ? "Saving…" : "Save Website Source"}
            </button>
          </div>
        </form>
      )}

      {editing && (
        <form onSubmit={handleSaveEdit} className="card stack gap-sm">
          <div className="row space-between">
            <h3>
              Edit Source: {editing.name} (<code>{editing.key}</code>)
            </h3>
            <button type="button" className="btn-xs btn-secondary" onClick={() => setEditing(null)}>
              Close
            </button>
          </div>
          <div className="inspector-grid">
            <label className="stack gap-xs small">
              Display Name
              <input value={editName} onChange={(e) => setEditName(e.target.value)} required />
            </label>
            <label className="stack gap-xs small">
              Base URL
              <input value={editUrl} onChange={(e) => setEditUrl(e.target.value)} required />
            </label>
            <label className="stack gap-xs small">
              Adapter
              <select value={editAdapter} onChange={(e) => setEditAdapter(e.target.value)}>
                {adapters.map((a) => (
                  <option key={a.key} value={a.key}>
                    {a.name} ({a.access_method})
                  </option>
                ))}
              </select>
            </label>
            <label className="stack gap-xs small">
              Categories
              <input value={editCategories} onChange={(e) => setEditCategories(e.target.value)} />
            </label>
          </div>
          <label className="stack gap-xs small">
            Adapter Configuration (JSON)
            <textarea rows={5} value={editConfigJson} onChange={(e) => setEditConfigJson(e.target.value)} />
          </label>
          <label className="stack gap-xs small">
            Notes
            <input value={editNotes} onChange={(e) => setEditNotes(e.target.value)} />
          </label>
          <label className="row gap-xs small">
            <input type="checkbox" checked={clearCooldown} onChange={(e) => setClearCooldown(e.target.checked)} />
            Clear active block cooldown / reset blocked status
          </label>
          <div>
            <button type="submit" disabled={busyId === editing.id}>
              {busyId === editing.id ? "Saving…" : "Save Changes"}
            </button>
          </div>
        </form>
      )}

      <div className="stack gap-sm">
        {loading && sources.length === 0 ? (
          <p className="muted">Loading configured website sources…</p>
        ) : (
          sources.map((s) => {
            const report = testResults[s.id];
            const runs = runsBySource[s.id];
            return (
              <article key={s.id} className="card stack gap-xs">
                <div className="row space-between wrap gap-sm">
                  <div className="stack gap-xs">
                    <div className="row gap-sm wrap">
                      <strong>{s.name}</strong>
                      <code>{s.key}</code>
                      <span className={`badge ${s.enabled ? "badge-ok" : ""}`}>
                        {s.enabled ? "ENABLED" : "DISABLED"}
                      </span>
                      <span className={`badge ${statusClass(s.status)}`}>{s.status.toUpperCase()}</span>
                      {s.in_cooldown && <span className="badge badge-warn">IN COOLDOWN</span>}
                      {s.is_default && <span className="badge">DEFAULT</span>}
                    </div>
                    <div className="small muted">
                      <a href={s.base_url} target="_blank" rel="noreferrer">
                        {s.base_url}
                      </a>{" "}
                      · Adapter: <code>{s.adapter}</code>
                      {s.adapter_meta ? ` (${s.adapter_meta.access_method})` : ""} · Categories:{" "}
                      {s.categories.join(", ")}
                    </div>
                    <div className="small muted">
                      Last success: {s.last_success_at ? new Date(s.last_success_at).toLocaleString() : "never"} ·
                      Last attempt: {s.last_attempt_at ? new Date(s.last_attempt_at).toLocaleString() : "never"} ·
                      Failures: {s.consecutive_failures}
                      {s.last_test_at
                        ? ` · Last test: ${s.last_test_ok ? "PASS" : "FAIL"} (${new Date(s.last_test_at).toLocaleString()})`
                        : ""}
                    </div>
                    {(s.last_error || s.status_detail) && (
                      <div className="small msg-warn">{s.last_error || s.status_detail}</div>
                    )}
                    {s.notes && <div className="small muted">{s.notes}</div>}
                  </div>

                  <div className="row gap-xs wrap">
                    <button
                      type="button"
                      className="btn-xs"
                      onClick={() => void runTest(s)}
                      disabled={busyId === s.id}
                    >
                      {busyId === s.id ? "Testing…" : "Test Source"}
                    </button>
                    <button
                      type="button"
                      className="btn-xs btn-secondary"
                      onClick={() => void toggleEnabled(s)}
                      disabled={busyId === s.id}
                    >
                      {s.enabled ? "Disable" : "Enable"}
                    </button>
                    <button type="button" className="btn-xs btn-secondary" onClick={() => startEdit(s)}>
                      Edit
                    </button>
                    <button
                      type="button"
                      className="btn-xs btn-secondary"
                      onClick={() => void loadRuns(s.id)}
                      disabled={busyId === s.id}
                    >
                      Recent Runs
                    </button>
                    {!s.is_default && (
                      <button
                        type="button"
                        className="btn-xs btn-danger"
                        onClick={() => void handleDelete(s)}
                        disabled={busyId === s.id}
                      >
                        Delete
                      </button>
                    )}
                  </div>
                </div>

                {report && (
                  <div className="hint-box small stack gap-xs mt-xs">
                    <div>
                      <strong>Live Test Result:</strong> {report.ok ? "PASSED" : "FAILED"} (status:{" "}
                      <code>{report.status}</code>
                      {report.http_status ? `, HTTP ${report.http_status}` : ""}
                      {report.robots_allowed !== undefined ? `, robots allowed: ${String(report.robots_allowed)}` : ""})
                      {report.listings_found !== undefined ? ` · ${report.listings_found} listings found` : ""}
                    </div>
                    {report.error && <div className="msg-err">{report.error}</div>}
                    {report.sample_products && report.sample_products.length > 0 && (
                      <ul>
                        {report.sample_products.map((sp) => (
                          <li key={sp.url}>
                            <a href={sp.url} target="_blank" rel="noreferrer">
                              {sp.name}
                            </a>{" "}
                            {sp.price ? `— ${sp.price} TL` : ""} ({sp.specs_count ?? 0} raw specs)
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                )}

                {runs && (
                  <details open className="mt-xs">
                    <summary className="small">Recent Source Runs ({runs.length})</summary>
                    {runs.length === 0 ? (
                      <p className="muted small">No runs recorded yet.</p>
                    ) : (
                      <table className="table mt-xs">
                        <thead>
                          <tr>
                            <th>Time</th>
                            <th>Purpose</th>
                            <th>Status</th>
                            <th>Method</th>
                            <th>Req / Listings</th>
                            <th>Error</th>
                          </tr>
                        </thead>
                        <tbody>
                          {runs.map((r) => (
                            <tr key={r.id}>
                              <td className="small">{new Date(r.started_at).toLocaleString()}</td>
                              <td className="small">{r.purpose}</td>
                              <td>
                                <span className={`badge ${statusClass(r.status)}`}>{r.status}</span>
                              </td>
                              <td className="small">{r.method ?? "n/a"}</td>
                              <td className="small">
                                {r.requests_made} / {r.listings_found}
                              </td>
                              <td className="small">{r.error ?? "—"}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    )}
                  </details>
                )}
              </article>
            );
          })
        )}
      </div>
    </section>
  );
}
