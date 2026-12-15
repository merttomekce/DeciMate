import { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";

import { AccountPage, accountHref, AdminSetupPage, WorkspaceAccount } from "./AccountPage";
import { ComparisonPage } from "./ComparisonPage";
import { draftWithModel, getModelStatus, replyWithModel } from "./agentModel";
import { getAccountStatus, type AccountStatus } from "./localAccount";
import { NewResearchForm } from "./ResearchForms";
import { SettingsPage } from "./SettingsPage";
import { SecondhandPage } from "./SecondhandPage";
import { ShoppingConversation } from "./ShoppingConversation";
import { ShortlistPage } from "./ShortlistPage";
import { WorkspaceIcon } from "./WorkspaceIcon";
import { useModelConnection } from "./useModelConnection";
import {
  categoryLabel, chooseResultSource, discoverProducts, draftResearch, listResearch, openResearch, provideCandidateEvidence,
  recheckCandidate, replyToNeeds, saveBrief, saveDecision, saveSelection, type Brief, type ProductAction,
  type ProvideEvidencePayload, type Research, type ResearchSummary,
} from "./research";
import "./styles.css";

const loadingSaved = "Loading saved research…";
const savingProduct = "Saving product…";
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
  const nextPage = new URLSearchParams(window.location.search).get("next");
  const authPath = path === "/register" ? "/register" : "/login";
  const needsSignIn = account?.available && !account.account && !["/guest", "/shortlist", "/compare", "/settings", "/secondhand"].includes(path);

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
    if (!account || ["/admin", "/admin/setup", "/shortlist", "/compare", "/settings", "/secondhand"].includes(path)) return;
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

  if (path === "/admin/setup") return <AdminSetupPage onActivated={(status) => {
    accountVersion.current += 1;
    window.history.replaceState(null, "", "/admin");
    setAccount(status);
  }} />;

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
          <a className="action-link" href={account.account ? "/" : "/guest"}>Back to DeciMate</a>
          {!account.account && <a className="action-link" href="/login?next=admin">Sign in</a>}
        </div>
      </section>
    </main>
  );

  if (needsSignIn) return <AccountPage creating={authPath === "/register"} onAuthenticated={(status) => {
    accountVersion.current += 1;
    setLocation(null);
    window.history.replaceState(null, "", nextPage === "admin" ? "/admin" : nextPage === "settings" ? "/settings" :
      nextPage === "secondhand" ? "/secondhand" : accountHref("/"));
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
  const modelConnection = useModelConnection();
  const { model, modelError, retryModelStatus, updateModelStatus } = modelConnection;
  const active = useRef(false);
  const onShortlistPage = window.location.pathname === "/shortlist";
  const onComparePage = window.location.pathname === "/compare";
  const onSettingsPage = window.location.pathname === "/settings";
  const onMarket = window.location.pathname === "/secondhand";
  const standalone = onSettingsPage || onMarket;
  const onProductPage = onShortlistPage || onComparePage;
  const onSubPage = onProductPage || standalone;
  const chatPath = account.account || !account.available ? "/" : "/guest";
  const fromResearch = standalone ? new URLSearchParams(window.location.search).get("research") : null;
  const researchId = research?.id ?? fromResearch;
  const researchQuery = researchId ? "?research=" + encodeURIComponent(researchId) : "";
  const shortlistUrl = "/shortlist" + researchQuery;
  const compareUrl = "/compare" + researchQuery;
  const chatUrl = chatPath + researchQuery;
  const settingsUrl = "/settings" + researchQuery;

  const present = useCallback((next: Research, opening = false) => {
    setResearch(next);
    if (opening) {
      if (window.matchMedia(phoneLayout).matches) setSavedExpanded(false);
      setProgress(null);
    }
    setSessions((previous) => [
      { id: next.id, request: next.request, category: next.brief.category,
        shortlisted: next.candidates.filter((item) => item.on_shortlist).length },
      ...previous.filter((item) => item.id !== next.id),
    ]);
    setLocation(next.id);
  }, []);

  useEffect(() => {
    active.current = true;
    const controller = new AbortController();
    async function restore() {
      if (onMarket) {
        setBusy(null);
        return;
      }
      try {
        const savedSessions = await listResearch(controller.signal);
        setSessions(savedSessions);
        if (standalone) return;
        const id = new URLSearchParams(window.location.search).get("research") ??
          (onProductPage ? savedSessions.find((item) => item.shortlisted > 0)?.id ?? savedSessions[0]?.id : undefined);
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
  }, [onMarket, onProductPage, standalone, present]);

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
    await perform("Checking stores and DeciMate second-hand listings…", () =>
      discoverProducts(current.id, (message) => setProgress(message)),
    );
    setProgress(null);
  }

  async function confirmAndFind(current: Research, brief: Brief, version = current.brief_version) {
    const next = await perform("I’ll use these details for the search…", () => saveBrief(current.id, brief, version));
    if (next && (!next.researched || next.refresh_pending) && !next.follow_up) await findProducts(next);
    return next !== null;
  }

  async function advance(next: Research | null) {
    if (!next || next.follow_up || next.brief.category === "other") return;
    if (!next.confirmed) await confirmAndFind(next, next.brief);
    else if (!next.researched || next.refresh_pending) await findProducts(next);
  }

  function startNew() {
    if (onSubPage) {
      window.location.assign(chatPath);
      return;
    }
    if (window.matchMedia(phoneLayout).matches) setSavedExpanded(false);
    setResearch(null);
    setProgress(null);
    setError("");
    setLocation(null);
  }

  const connected = model?.connected === true;
  const productActions = {
    busy: !!busy,
    onChoose: (id: string | null) => {
      if (research) void perform("Saving your choice…", () => saveSelection(research.id, id));
    },
    onProductAction: (id: string, action: ProductAction, reason?: string) => {
      if (research) void perform(savingProduct, () => saveDecision(research.id, id, action,
        reason ?? (action === "eliminate" ? "Excluded by user." : undefined)));
    },
    onRecheck: (id: string) => {
      if (research) void perform("Checking product sources…", () => recheckCandidate(research.id, id));
    },
    onProvideEvidence: async (id: string, payload: ProvideEvidencePayload) => {
      if (!research) return false;
      const updated = await perform("Updating product evidence…", () => provideCandidateEvidence(research.id, id, payload));
      return updated !== null;
    },
  };

  const navigation = <nav aria-label="DeciMate" className="product-nav">
    <a href={chatUrl} aria-current={!onSubPage ? "page" : undefined}>Research</a>
    <a href={"/secondhand" + researchQuery} aria-current={onMarket ? "page" : undefined}>
      <WorkspaceIcon name="tag" />Second Hand
    </a>
  </nav>;

  if (onMarket) return <main className="workspace market-workspace">
    <header className="product-header">
      <a href={chatUrl} className="wordmark"><span className="brand-mark"><WorkspaceIcon name="brand" /></span>DeciMate</a>
      {navigation}
    </header>
    <SecondhandPage signedIn={!!account.account} connected={connected} chatUrl={chatUrl} />
  </main>;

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
            <span className="history-chevron"><WorkspaceIcon name="chevron" /></span>
          </button>
          <a className="rail-shortlist" href={shortlistUrl} aria-label="Shortlist" title="Shortlist"
            aria-current={onShortlistPage ? "page" : undefined}>
            <WorkspaceIcon name="bookmark" /><span>Shortlist</span>
          </a>
          <a className="rail-shortlist" href={compareUrl} aria-label="Feature Comparison" title="Feature Comparison"
            aria-current={onComparePage ? "page" : undefined}>
            <WorkspaceIcon name="compare" />
            <span className="rail-label-full" aria-hidden="true">Feature Comparison</span>
            <span className="rail-label-short" aria-hidden="true">Compare</span>
          </a>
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
                        if (onSubPage) {
                          window.location.assign(chatPath + "?research=" + encodeURIComponent(item.id));
                        } else if (research?.id !== item.id) {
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
        <div className="sidebar-footer">
          <a className="rail-shortlist rail-settings" href={settingsUrl} aria-label="Model settings" title="Model settings"
            aria-current={onSettingsPage ? "page" : undefined}>
            <WorkspaceIcon name="settings" />
            <span className="rail-label-full" aria-hidden="true">Model settings</span>
            <span className="rail-label-short" aria-hidden="true">Settings</span>
          </a>
          <WorkspaceAccount status={account} disabled={!!busy} onSignOut={onAccountChange} />
        </div>
      </aside>

      <main className={"workspace" + (research && !onSubPage ? " workspace-research" : "")}>
        {onSubPage && navigation}
        {onSettingsPage ?
          <SettingsPage status={account} researchUrl={chatUrl} modelConnection={modelConnection} />
        : onShortlistPage ? <>
          {busy === loadingSaved && <p role="status">Loading your shortlist…</p>}
          {error && <p className="error" role="alert">{error}</p>}
          <ShortlistPage research={research} sessions={sessions} chatUrl={chatUrl} compareUrl={compareUrl} {...productActions}
            onOpen={(id) => void perform("Opening conversation…", () => openResearch(id), true)} />
        </> : onComparePage ? <>
          {busy === loadingSaved && <p role="status">Loading feature comparison…</p>}
          {error && <p className="error" role="alert">{error}</p>}
          <ComparisonPage key={research?.id} research={research} sessions={sessions} chatUrl={chatUrl} shortlistUrl={shortlistUrl} busy={!!busy}
            onOpen={(id) => void perform("Opening conversation…", () => openResearch(id), true)} />
        </> : <>
        <header className="page-heading workspace-heading">
          <span className="workspace-label">
            {connected || research?.mode === "model" ? "Model research" : "Automated research"}
          </span>
          {navigation}
          {research && <h1>{categoryLabel(research.brief.category)} research</h1>}
        </header>
        {modelError && <div className="error model-status-error">
          <p role="alert">{modelError}</p>
          <button type="button" onClick={retryModelStatus}>Check again</button>
        </div>}
        {model && !connected && research && <p className="notice">
          {research.mode === "model" ? "Reconnect your model" : "Connect a model"} in <a className="action-link" href={settingsUrl}>Model settings</a> for agent chat.
        </p>}
        {!research && <><p className={busy === loadingSaved ? "visually-hidden" : "live-status"} role="status">{busy}</p>
          {error && <p role="alert" className="error">{error}</p>}</>}
        {!research && <NewResearchForm busy={!!busy || model === null} modelConnected={connected} onDraft={(message) =>
          void perform("Reading your request…", async () => {
            const status = await getModelStatus();
            updateModelStatus(status);
            if (status.connected) return draftWithModel(message);
            if (connected) throw new Error("Reconnect your model in Model settings, then try again.");
            return draftResearch(message);
          }, true).then(advance)} />}

        {research && <ShoppingConversation key={research.id} research={research} modelConnected={connected} {...productActions}
          status={progress ?? (busy === savingProduct ? null : busy)} error={error} shortlistUrl={shortlistUrl} compareUrl={compareUrl}
          onReply={async (answer) => {
            const payload = { answer, turn_count: research.needs_turns.length, brief_version: research.brief_version };
            const next = await perform("I’m working on your reply…", async () => {
              if (answer === null) return replyToNeeds(research.id, payload);
              const status = await getModelStatus();
              updateModelStatus(status);
              if (status.connected) return replyWithModel(research.id, payload);
              if (connected || research.mode === "model") {
                throw new Error("Reconnect your model in Model settings, then send your message again.");
              }
              return replyToNeeds(research.id, payload);
            });
            if (next && (!next.confirmed || next.brief_version !== research.brief_version)) await advance(next);
            return next !== null;
          }}
          onEdit={(brief, version) => confirmAndFind(research, brief, version)}
          onContinue={() => void confirmAndFind(research, research.brief)}
          onRun={() => void findProducts(research)}
          onSource={source => void perform("Updating product results…", () => chooseResultSource(research.id, source))}
        />}
        </>}
      </main>
    </div>
  );
}
