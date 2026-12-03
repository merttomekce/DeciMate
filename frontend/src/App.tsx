import { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";

import { AccountPage, accountHref, WorkspaceAccount } from "./AccountPage";
import { ModelConnectionPanel } from "./ModelConnectionPanel";
import { draftWithModel, replyWithModel, runWithModel, type ModelStatus } from "./agentModel";
import { getAccountStatus, type AccountStatus } from "./localAccount";
import { NewResearchForm } from "./ResearchForms";
import { ShoppingConversation } from "./ShoppingConversation";
import { WorkspaceIcon } from "./WorkspaceIcon";
import {
  categoryLabel, draftResearch, listResearch, openResearch, replyToNeeds, runResearch, saveBrief,
  saveDecision, saveSelection, type Brief, type Research, type ResearchSummary,
} from "./research";
import "./styles.css";

const loadingSaved = "Loading saved research…";
const phoneLayout = "(max-width: 740px)";
const AdminWorkspace = lazy(() => import("./AdminWorkspace"));

const categoryIcons = {
  television: "television",
  laptop: "laptop",
  monitor: "television",
  headphones: "headphones",
  smartphone: "smartphone",
  other: "folder",
} as const satisfies Record<ResearchSummary["category"], Parameters<typeof WorkspaceIcon>[0]["name"]>;
function setLocation(id: string | null) {
  const url = new URL(window.location.href);
  if (id) url.searchParams.set("research", id);
  else url.searchParams.delete("research");
  url.searchParams.delete("view");
  window.history.replaceState(null, "", url);
}

export function App() {
  const [account, setAccount] = useState<AccountStatus | null>(null);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const accountVersion = useRef(0);
  const path = window.location.pathname;
  const authPath = path === "/register" ? "/register" : "/login";
  const needsSignIn = account?.available && !account.account && path !== "/guest";

  useEffect(() => {
    const controller = new AbortController();
    async function refresh() {
      const version = ++accountVersion.current;
      try {
        const status = await getAccountStatus(controller.signal);
        if (!controller.signal.aborted && version === accountVersion.current) {
          setAccount(status);
          setError("");
        }
      } catch (problem) {
        if (!controller.signal.aborted && version === accountVersion.current) {
          setError(problem instanceof Error ? problem.message : "Could not load your local account.");
        }
      }
    }
    void refresh();
    window.addEventListener("focus", refresh);
    return () => {
      controller.abort();
      window.removeEventListener("focus", refresh);
    };
  }, [retry]);

  useEffect(() => {
    if (!account || path === "/admin") return;
    const next = needsSignIn ? authPath : account.account || !account.available ? "/" : "/guest";
    if (path !== next) window.history.replaceState(null, "", accountHref(next));
  }, [account, authPath, needsSignIn, path]);

  if (!account) return (
    <main className="workspace workspace-loading">
      <h1>DeciMate</h1>
      {error ? <>
        <p role="alert" className="error">{error}</p>
        <button onClick={() => { setError(""); setRetry((count) => count + 1); }}>Try again</button>
      </> : <p role="status">Loading workspace…</p>}
    </main>
  );

  if (path === "/admin") return account.account?.admin ? (
    <Suspense fallback={<main className="admin-workspace"><p role="status">Loading admin workspace…</p></main>}>
      <AdminWorkspace username={account.account.username} />
    </Suspense>
  ) : (
    <main className="admin-workspace admin-restricted">
      <section className="panel">
        <h1>Admin access required</h1>
        <p>Sign in with an administrator account to open this workspace.</p>
        <div className="actions">
          <a href={account.account ? "/" : "/guest"}>Back to DeciMate</a>
          {!account.account && <a href="/login">Sign in</a>}
        </div>
      </section>
    </main>
  );

  if (needsSignIn) return <AccountPage creating={authPath === "/register"} onAuthenticated={(status) => {
    accountVersion.current += 1;
    setLocation(null);
    window.history.replaceState(null, "", accountHref("/"));
    setAccount(status);
  }} />;

  return <Workspace key={account.account?.id ?? "guest"} account={account} onAccountChange={(status) => {
    accountVersion.current += 1;
    window.history.replaceState(null, "", "/login");
    setAccount(status);
  }} />;
}

function Workspace({ account, onAccountChange }: {
  account: AccountStatus;
  onAccountChange: (status: AccountStatus) => void;
}) {
  const [savedExpanded, setSavedExpanded] = useState(false);
  const [sessions, setSessions] = useState<ResearchSummary[]>([]);
  const [research, setResearch] = useState<Research | null>(null);
  const [busy, setBusy] = useState<string | null>(loadingSaved);
  const [error, setError] = useState("");
  const [progress, setProgress] = useState<string | null>(null);
  const [model, setModel] = useState<ModelStatus | null>(null);
  const active = useRef(false);

  const present = useCallback((next: Research, opening = false) => {
    setResearch(next);
    if (opening) {
      if (window.matchMedia(phoneLayout).matches) setSavedExpanded(false);
      setProgress(null);
    }
    setSessions((previous) => [
      { id: next.id, request: next.request, category: next.brief.category },
      ...previous.filter((item) => item.id !== next.id),
    ]);
    setLocation(next.id);
  }, []);

  useEffect(() => {
    active.current = true;
    const controller = new AbortController();
    async function restore() {
      try {
        setSessions(await listResearch(controller.signal));
        const id = new URLSearchParams(window.location.search).get("research");
        if (id) present(await openResearch(id, controller.signal), true);
      } catch (problem) {
        if (!controller.signal.aborted) {
          setError(problem instanceof Error ? problem.message : "Could not restore research.");
        }
      } finally {
        if (!controller.signal.aborted) setBusy(null);
      }
    }
    void restore();
    return () => {
      active.current = false;
      controller.abort();
    };
  }, [present]);

  async function perform(label: string, action: () => Promise<Research>, opening = false) {
    setBusy(label);
    setError("");
    try {
      const next = await action();
      if (!active.current) return null;
      present(next, opening);
      return next;
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "The request failed.");
      return null;
    } finally {
      setBusy(null);
    }
  }

  async function findProducts(current: Research) {
    setProgress(null);
    await perform("Finding products…", () => current.mode === "model"
      ? runWithModel(current.id)
      : runResearch(current.id, setProgress));
    setProgress(null);
  }

  async function confirmAndFind(current: Research, brief: Brief) {
    const next = await perform("Saving your brief…", () => saveBrief(current.id, brief));
    if (next && !next.researched) await findProducts(next);
  }

  function startNew() {
    if (window.matchMedia(phoneLayout).matches) setSavedExpanded(false);
    setResearch(null);
    setProgress(null);
    setError("");
    setLocation(null);
  }

  const connected = model?.connected === true;

  return (
    <div className="app-shell">
      <aside className="sidebar" data-expanded={savedExpanded} aria-label="Research library" onKeyDown={(event) => {
        if (event.key === "Escape" && savedExpanded) {
          setSavedExpanded(false);
          event.currentTarget.querySelector<HTMLButtonElement>(".saved-toggle")?.focus();
        }
      }}>
        <div className="sidebar-header">
          <button type="button" className="wordmark sidebar-brand"
            aria-label={savedExpanded ? "Collapse DeciMate sidebar" : "Expand DeciMate sidebar"}
            aria-expanded={savedExpanded} aria-controls="saved-research"
            onClick={() => setSavedExpanded((expanded) => !expanded)}>
            <span className="brand-mark"><WorkspaceIcon name="brand" /></span>
            <span className="wordmark-copy">DeciMate<small>Decision studio</small></span>
            <span className="brand-tooltip" aria-hidden="true">DeciMate</span>
          </button>
          <button className="new-session" title="New research" aria-label="New research" disabled={!!busy} onClick={startNew}>
            <WorkspaceIcon name="plus" />
            <span className="new-session-full">New research</span>
            <span className="new-session-short">New</span>
          </button>
          <button className="saved-toggle" aria-label="Research history" aria-expanded={savedExpanded}
            aria-controls="saved-research" onClick={() => setSavedExpanded((expanded) => !expanded)}>
            <WorkspaceIcon name="folder" />
            <span className="history-label">History</span>
            <span className="history-caption" aria-hidden="true">History</span>
            <span className="history-chevron"><WorkspaceIcon name="chevron" /></span>
          </button>
        </div>
        <section className="saved-research" id="saved-research" aria-labelledby="saved-heading"
          aria-hidden={!savedExpanded} inert={!savedExpanded}>
          <div className="saved-research-content">
            <h2 id="saved-heading">Recent research</h2>
            {sessions.length ? (
              <ul className="session-list">
                {sessions.map((item) => (
                  <li key={item.id}>
                    <button className="session" aria-current={research?.id === item.id ? "true" : undefined}
                      title={item.request} disabled={!!busy} onClick={() => {
                        if (research?.id !== item.id) {
                          void perform("Opening saved research…", () => openResearch(item.id), true);
                        } else if (window.matchMedia(phoneLayout).matches) setSavedExpanded(false);
                      }}>
                      <span className="session-icon"><WorkspaceIcon name={categoryIcons[item.category]} /></span>
                      <span className="session-copy">
                        <span className="session-name">{item.request}</span>
                        <small>{categoryLabel(item.category)}</small>
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            ) : <p className="sidebar-empty">Saved sessions will appear here.</p>}
          </div>
        </section>
        <WorkspaceAccount status={account} disabled={!!busy} onSignOut={onAccountChange} />
      </aside>

      <main className="workspace">
        <header className="page-heading workspace-heading">
          {research && <h1>{categoryLabel(research.brief.category)} research</h1>}
          <span className="workspace-label">
            {(research?.mode ?? (connected ? "model" : "demo")) === "demo" ? "Demo research" : "Model research"}
          </span>
        </header>
        <p className={busy === loadingSaved ? "visually-hidden" : "live-status"} role="status">{busy}</p>
        {error && <p role="alert" className="error">{error}</p>}
        {!research && <NewResearchForm busy={!!busy || model === null} modelConnected={connected} onDraft={(message) =>
          void perform("Reading your request…", () => connected ? draftWithModel(message) : draftResearch(message), true)} />}

        {research && <ShoppingConversation key={research.id} research={research} busy={!!busy} progress={progress}
          onReply={async (answer) => {
            const payload = { answer, turn_count: research.needs_turns.length };
            const send = research.mode === "model" && answer !== null ? replyWithModel : replyToNeeds;
            return !!await perform("Updating your brief…", () => send(research.id, payload));
          }}
          onConfirm={(brief) => void confirmAndFind(research, brief)}
          onRun={() => void findProducts(research)}
          onChoose={(id) => void perform("Saving your choice…", () => saveSelection(research.id, id))}
          onShortlist={(id) => void perform("Saving product…", () => saveDecision(research.id, id, "shortlist"))}
        />}
        <ModelConnectionPanel status={model} onStatus={setModel} canSaveProfiles={!!account.account} />
      </main>
    </div>
  );
}
