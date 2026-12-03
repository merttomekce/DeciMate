import { useCallback, useEffect, useState } from "react";
import { AdminApp } from "./admin/AdminApp";
import { api, ApiError } from "./api/client";
import type { LLMStatus, QuestionHint, RestoreSnapshot, SessionSummary } from "./api/types";
import { ChatPanel } from "./components/ChatPanel";
import { DecisionMap } from "./components/DecisionMap";
import { HistoryPanel } from "./components/HistoryPanel";
import { LlmPanel } from "./components/LlmPanel";
import { ProductResultsPanel } from "./components/ProductResultsPanel";
import { RequirementsSummary } from "./components/RequirementsSummary";
import { Sidebar } from "./components/Sidebar";

type SecondaryView = "workspace" | "map" | "history" | "llm";

function UserWorkspace() {
  const [apiUp, setApiUp] = useState<boolean | null>(null);
  const [llmStatus, setLlmStatus] = useState<LLMStatus | null>(null);
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [snapshot, setSnapshot] = useState<RestoreSnapshot | null>(null);
  const [questions, setQuestions] = useState<QuestionHint[]>([]);
  const [readyToConfirm, setReadyToConfirm] = useState(false);
  const [autoResearchNonce, setAutoResearchNonce] = useState(0);
  const [view, setView] = useState<SecondaryView>("workspace");
  const [error, setError] = useState<string | null>(null);

  const loadSnapshot = useCallback(async (sid: string) => {
    const snap = await api.restoreSession(sid);
    setSnapshot(snap);
    const lastAssistant = [...snap.messages].reverse().find((m) => m.role === "assistant");
    setQuestions(Array.isArray(lastAssistant?.meta?.questions) ? lastAssistant.meta.questions : []);
    setReadyToConfirm(Boolean(lastAssistant?.meta?.ready_to_confirm));
  }, []);

  const refreshAll = useCallback(async () => {
    const list = await api.listSessions();
    setSessions(list);
    if (activeId) {
      await loadSnapshot(activeId);
    }
  }, [activeId, loadSnapshot]);

  useEffect(() => {
    async function init() {
      try {
        await api.health();
        setApiUp(true);
        const [llm, list] = await Promise.all([api.getLlmStatus(), api.listSessions()]);
        setLlmStatus(llm);
        setSessions(list);
        if (list.length > 0) {
          setActiveId(list[0].id);
          await loadSnapshot(list[0].id);
        }
      } catch (err) {
        setApiUp(false);
        setError(err instanceof ApiError ? err.message : "Backend API unavailable.");
      }
    }
    void init();
  }, [loadSnapshot]);

  async function handleNewSession() {
    setError(null);
    try {
      const created = await api.createSession();
      setSessions((prev) => [created, ...prev]);
      setActiveId(created.id);
      await loadSnapshot(created.id);
      setView("workspace");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not create research session.");
    }
  }

  async function handleSelectSession(sid: string) {
    setError(null);
    setActiveId(sid);
    setView("workspace");
    try {
      await loadSnapshot(sid);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not restore session.");
    }
  }

  return (
    <div className="shell-layout">
      <Sidebar
        sessions={sessions}
        activeId={activeId}
        llmStatus={llmStatus}
        onNewSession={() => void handleNewSession()}
        onSelectSession={(id) => void handleSelectSession(id)}
        onOpenLlmSettings={() => setView("llm")}
      />

      <div className="workspace-main">
        <header className="workspace-topbar">
          <div className="row gap-sm wrap">
            <span className={`badge ${apiUp ? "badge-ok" : "badge-warn"}`}>
              {apiUp === null ? "Checking API…" : apiUp ? "API connected" : "API unavailable"}
            </span>
            {snapshot && <strong>{snapshot.research.title}</strong>}
          </div>

          <div className="tabs" role="tablist" aria-label="Workspace views">
            <button
              type="button"
              className={view === "workspace" ? "tab-active" : ""}
              onClick={() => setView("workspace")}
            >
              Research Workspace
            </button>
            <button
              type="button"
              className={view === "map" ? "tab-active" : ""}
              onClick={() => setView("map")}
              disabled={!snapshot}
            >
              Decision Map
            </button>
            <button
              type="button"
              className={view === "history" ? "tab-active" : ""}
              onClick={() => setView("history")}
              disabled={!snapshot}
            >
              Decision History
            </button>
            <button
              type="button"
              className={view === "llm" ? "tab-active" : ""}
              onClick={() => setView("llm")}
            >
              Model Settings
            </button>
          </div>
        </header>

        {error && <p className="msg-err">{error}</p>}
        {snapshot?.notice && <p className="msg-warn">{snapshot.notice}</p>}

        {view === "llm" ? (
          <LlmPanel status={llmStatus} onChanged={setLlmStatus} />
        ) : !activeId || !snapshot ? (
          <section className="card stack gap-sm">
            <h2>Start a New Product Research</h2>
            <p className="muted">
              Click <strong>+ New Product Research</strong> to describe what you want to buy, or pick a saved research
              session from the sidebar.
            </p>
            <div>
              <button type="button" onClick={() => void handleNewSession()} disabled={!apiUp}>
                + New Product Research
              </button>
            </div>
          </section>
        ) : view === "map" ? (
          <DecisionMap sessionId={activeId} mapData={snapshot.decision_map} onUpdated={() => void refreshAll()} />
        ) : view === "history" ? (
          <HistoryPanel
            sessionId={activeId}
            history={snapshot.decision_history}
            candidates={snapshot.candidates}
            onUpdated={() => void refreshAll()}
          />
        ) : (
          <main className="workspace-grid">
            <div className="workspace-col-left">
              <ChatPanel
                sessionId={activeId}
                messages={snapshot.messages}
                questions={questions}
                readyToConfirm={readyToConfirm}
                briefConfirmed={snapshot.brief.confirmed}
                onReply={(_, nextQs, ready) => {
                  setQuestions(nextQs);
                  setReadyToConfirm(ready);
                  void refreshAll();
                }}
              />
            </div>

            <div className="workspace-col-right stack gap-md">
              <RequirementsSummary
                key={`${snapshot.brief.research_id}-${snapshot.brief.revision}`}
                sessionId={activeId}
                brief={snapshot.brief}
                onUpdated={(confirmedNow) => {
                  void refreshAll().then(() => {
                    if (confirmedNow) {
                      setAutoResearchNonce((n) => n + 1);
                    }
                  });
                }}
              />
              <ProductResultsPanel
                sessionId={activeId}
                briefConfirmed={snapshot.brief.confirmed}
                grouped={snapshot.results_grouped}
                evidence={snapshot.evidence}
                suggestions={snapshot.suggestions}
                blockers={snapshot.blockers}
                latestRun={snapshot.latest_run}
                autoResearchNonce={autoResearchNonce}
                onUpdated={() => void refreshAll()}
              />
            </div>
          </main>
        )}
      </div>
    </div>
  );
}

export function App() {
  const isAdminRoute = typeof window !== "undefined" && window.location.pathname.startsWith("/admin");
  return isAdminRoute ? <AdminApp /> : <UserWorkspace />;
}
