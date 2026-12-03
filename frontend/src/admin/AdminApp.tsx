import { useCallback, useEffect, useRef, useState } from "react";
import {
  adminApi,
  streamAdminRun,
  type AdminOverviewData,
  type AdminSessionDetail,
  type AdminSessionListItem,
  type AdminWorkflowData,
  type AdminWorkflowNode,
} from "../api/adminClient";
import { ApiError } from "../api/client";
import { AdminLogin } from "./AdminLogin";
import { AgentWorkflowMap } from "./AgentWorkflowMap";
import { NodeInspector } from "./NodeInspector";
import { SourcesManager } from "./SourcesManager";

type AdminTab = "monitor" | "sources";

export function AdminApp() {
  const [username, setUsername] = useState<string | null>(null);
  const [authChecked, setAuthChecked] = useState(false);
  const [tab, setTab] = useState<AdminTab>("monitor");
  const [overview, setOverview] = useState<AdminOverviewData | null>(null);
  const [sessions, setSessions] = useState<AdminSessionListItem[]>([]);
  const [selectedSessionId, setSelectedSessionId] = useState<string | null>(null);
  const [sessionDetail, setSessionDetail] = useState<AdminSessionDetail | null>(null);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [workflow, setWorkflow] = useState<AdminWorkflowData | null>(null);
  const [selectedNode, setSelectedNode] = useState<AdminWorkflowNode | null>(null);
  const [error, setError] = useState<string | null>(null);
  const stopStreamRef = useRef<(() => void) | null>(null);

  const loadDashboard = useCallback(async () => {
    const [ov, sessList] = await Promise.all([adminApi.overview(), adminApi.sessions()]);
    setOverview(ov);
    setSessions(sessList);
    if (!selectedSessionId && sessList.length > 0) {
      setSelectedSessionId(sessList[0].id);
    }
  }, [selectedSessionId]);

  const loadSession = useCallback(async (sid: string) => {
    const detail = await adminApi.sessionDetail(sid);
    setSessionDetail(detail);
    if (detail.runs.length > 0) {
      setSelectedRunId((prev) => (prev && detail.runs.some((r) => r.id === prev) ? prev : detail.runs[0].id));
    } else {
      setSelectedRunId(null);
      setWorkflow(null);
      setSelectedNode(null);
    }
  }, []);

  const loadWorkflow = useCallback(async (runId: string) => {
    const wf = await adminApi.runWorkflow(runId);
    setWorkflow(wf);
    setSelectedNode((prev) => (prev ? wf.nodes.find((n) => n.id === prev.id) ?? null : wf.nodes[0] ?? null));
  }, []);

  useEffect(() => {
    void adminApi
      .me()
      .then((res) => {
        setUsername(res.username);
        setAuthChecked(true);
      })
      .catch(() => {
        setUsername(null);
        setAuthChecked(true);
      });
  }, []);

  useEffect(() => {
    if (!username) return;
    void loadDashboard().catch((err) => {
      setError(err instanceof ApiError ? err.message : "Failed to load admin overview");
    });
  }, [username, loadDashboard]);

  useEffect(() => {
    if (!username || !selectedSessionId) return;
    void loadSession(selectedSessionId).catch((err) => {
      setError(err instanceof ApiError ? err.message : "Failed to load session detail");
    });
  }, [username, selectedSessionId, loadSession]);

  useEffect(() => {
    stopStreamRef.current?.();
    if (!username || !selectedRunId) return;
    void loadWorkflow(selectedRunId).catch((err) => {
      setError(err instanceof ApiError ? err.message : "Failed to load workflow");
    });
    stopStreamRef.current = streamAdminRun(
      selectedRunId,
      () => void loadWorkflow(selectedRunId),
      () => void loadWorkflow(selectedRunId),
    );
    return () => {
      stopStreamRef.current?.();
    };
  }, [username, selectedRunId, loadWorkflow]);

  async function handleLogout() {
    await adminApi.logout();
    setUsername(null);
    setOverview(null);
    setSessionDetail(null);
    setWorkflow(null);
  }

  if (!authChecked) {
    return <main className="app-shell">Checking administrator session…</main>;
  }

  if (!username) {
    return <AdminLogin onLoggedIn={(u) => setUsername(u)} />;
  }

  return (
    <div className="admin-shell">
      <header className="topbar">
        <div className="row gap-md">
          <h1>DeciMate Admin &amp; Agent Monitor</h1>
          <span className="badge badge-ok">Signed in: {username}</span>
        </div>
        <div className="row gap-sm">
          <div className="tabs" role="tablist" aria-label="Admin sections">
            <button
              type="button"
              className={tab === "monitor" ? "tab-active" : ""}
              onClick={() => setTab("monitor")}
            >
              Agent Monitor
            </button>
            <button
              type="button"
              className={tab === "sources" ? "tab-active" : ""}
              onClick={() => setTab("sources")}
            >
              Website Sources
            </button>
          </div>
          <button type="button" className="btn-secondary" onClick={() => void loadDashboard()}>
            Refresh
          </button>
          <button type="button" className="btn-secondary" onClick={() => void handleLogout()}>
            Sign Out
          </button>
        </div>
      </header>

      {error && <p className="msg-err mt-sm">{error}</p>}

      {overview && (
        <section className="grid-stats mt-sm">
          <div className="card">
            <div className="muted small">Sessions</div>
            <strong>{overview.counts.sessions}</strong>
          </div>
          <div className="card">
            <div className="muted small">Runs (Total / Running / Failed)</div>
            <strong>
              {overview.counts.runs_total} / {overview.counts.runs_running} / {overview.counts.runs_failed}
            </strong>
          </div>
          <div className="card">
            <div className="muted small">Pending Products</div>
            <strong>{overview.counts.pending_candidates}</strong>
          </div>
          <div className="card">
            <div className="muted small">Sources (Enabled / Blocked)</div>
            <strong>
              {overview.counts.sources_enabled ?? 0} / {overview.counts.sources_total ?? 0} (
              {overview.counts.sources_blocked ?? 0} blocked)
            </strong>
          </div>
        </section>
      )}

      {tab === "sources" ? (
        <SourcesManager />
      ) : (
        <div className="admin-layout mt-sm">
        <aside className="card stack gap-sm">
          <h2>Research Sessions</h2>
          {sessions.length === 0 ? (
            <p className="muted small">No sessions recorded yet.</p>
          ) : (
            <div className="stack gap-xs">
              {sessions.map((s) => (
                <button
                  key={s.id}
                  type="button"
                  className={`session-item ${s.id === selectedSessionId ? "session-item-active" : ""}`}
                  onClick={() => setSelectedSessionId(s.id)}
                >
                  <span className="session-item-title">{s.title}</span>
                  <span className="session-item-meta">
                    {s.category ?? "draft"} · {s.total_candidates} cands · {s.failed_executions} errors
                  </span>
                </button>
              ))}
            </div>
          )}
        </aside>

        <main className="stack gap-md">
          {sessionDetail && (
            <section className="card stack gap-sm">
              <div className="row space-between wrap gap-sm">
                <div>
                  <h2>Session: {sessionDetail.session.title}</h2>
                  <div className="muted small">
                    ID: <code>{sessionDetail.session.id}</code> · Category: {sessionDetail.session.category ?? "n/a"} ·
                    Brief rev {sessionDetail.session.brief_revision}
                  </div>
                </div>
                {sessionDetail.runs.length > 0 && (
                  <select
                    aria-label="Select research run"
                    value={selectedRunId ?? ""}
                    onChange={(e) => setSelectedRunId(e.target.value)}
                  >
                    {sessionDetail.runs.map((r) => (
                      <option key={r.id} value={r.id}>
                        {r.task} — {r.status} ({new Date(r.started_at).toLocaleTimeString()})
                      </option>
                    ))}
                  </select>
                )}
              </div>

              {workflow ? (
                <>
                  <AgentWorkflowMap
                    workflow={workflow}
                    selectedNodeId={selectedNode?.id ?? null}
                    onSelectNode={setSelectedNode}
                  />
                  <NodeInspector node={selectedNode} />
                </>
              ) : (
                <p className="muted small">No research pipeline runs for this session yet.</p>
              )}

              <details>
                <summary className="small">
                  All Agent Executions ({sessionDetail.executions.length}) &amp; Decision Trace (
                  {sessionDetail.decision_trace.length})
                </summary>
                <table className="table mt-xs">
                  <thead>
                    <tr>
                      <th>#</th>
                      <th>Agent</th>
                      <th>Step</th>
                      <th>Status</th>
                      <th>Validation / Error</th>
                    </tr>
                  </thead>
                  <tbody>
                    {sessionDetail.executions.map((ex) => (
                      <tr key={ex.id}>
                        <td>{ex.seq}</td>
                        <td>{ex.agent_name}</td>
                        <td>{ex.step}</td>
                        <td>
                          <span className={`badge wf-badge-${ex.status}`}>{ex.status}</span>
                        </td>
                        <td className="small">
                          {ex.error ? <span className="msg-err">{ex.error}</span> : JSON.stringify(ex.validation)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </details>
            </section>
          )}
        </main>
      </div>
      )}
    </div>
  );
}
