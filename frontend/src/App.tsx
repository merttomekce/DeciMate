import { demo } from "./demo";
import { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";

import { AccountPage, accountHref, AdminSetupPage, WorkspaceAccount } from "./AccountPage";
import { ComparisonPage } from "./ComparisonPage";
import { draftWithModel, getModelStatus, replyWithModel } from "./agentModel";
import { getAccountStatus, type AccountStatus } from "./localAccount";
import { NewResearchForm } from "./ResearchForms";
import { SettingsPage } from "./SettingsPage";
import { SecondhandPage, useListingLibrary } from "./SecondhandPage";
import { ShoppingConversation } from "./ShoppingConversation";
import { ShortlistPage } from "./ShortlistPage";
import { WorkspaceIcon } from "./WorkspaceIcon";
import { useModelConnection } from "./useModelConnection";
import {
  categoryLabel, chooseResultSource, deleteResearch, discoverProducts, draftResearch, listResearch, openResearch, provideCandidateEvidence,
  recheckCandidate, replyToNeeds, saveBrief, saveDecision, saveSelection, type Activity, type Brief, type ProductAction,
  type ProvideEvidencePayload, type Research, type ResearchSummary,
} from "./research";
import { changePage, stopPageMotion } from "./workspaceMotion";
import "./styles.css";
import "./motion.css";

const loadingSaved = "Loading saved research…";
const searching = "Searching…";
const savingProduct = "Saving product…";
const phoneLayout = "(max-width: 740px)";
const AdminWorkspace = lazy(() => import("./AdminWorkspace"));

const categoryIcons: Record<string, Parameters<typeof WorkspaceIcon>[0]["name"]> = {
  television: "television",
  laptop: "laptop",
  monitor: "television",
  headphones: "headphones",
  smartphone: "smartphone",
  other: "folder",
};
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

  if (!demo && path === "/admin/setup") return <AdminSetupPage onActivated={(status) => {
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

type WorkspaceRoute = { path: string; researchPath: string; marketSearch: string | null };

function readRoute(previous?: WorkspaceRoute): WorkspaceRoute {
  const path = location.pathname;
  return {
    path,
    researchPath: path === "/secondhand" || path === "/settings" ? previous?.researchPath ?? "/" : path,
    marketSearch: path === "/secondhand" ? location.search : previous?.marketSearch ?? null,
  };
}

function pageDepth(route: WorkspaceRoute) {
  const market = route.path === "/secondhand";
  const params = new URLSearchParams(route.marketSearch ?? "");
  if (market && (params.has("sell") || params.has("listing"))) return 3;
  const page = market ? params.get("view") : route.researchPath.slice(1);
  return page === "compare" ? 2 : page === "shortlist" ? 1 : 0;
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
  const [activity, setActivity] = useState<Activity | null>(null);
  const [pendingDelete, setPendingDelete] = useState<ResearchSummary | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [deleteError, setDeleteError] = useState("");
  const discoveryAbort = useRef<AbortController | null>(null);
  const modelConnection = useModelConnection();
  const visionConnection = useModelConnection("vision");
  const separate = visionConnection.model?.selected;
  const photoConnection = separate ? visionConnection : modelConnection;
  const { model, modelError, retryModelStatus, updateModelStatus } = modelConnection;
  const active = useRef(false);
  const [route, setRoute] = useState(() => readRoute());
  const { marketSearch, researchPath } = route;
  const onShortlistPage = researchPath === "/shortlist";
  const onComparePage = researchPath === "/compare";
  const onSettingsPage = route.path === "/settings";
  const onMarket = route.path === "/secondhand";
  const marketMode = onMarket || (onSettingsPage && new URLSearchParams(location.search).get("from") === "secondhand");
  const library = useListingLibrary(marketMode, onMarket ? marketSearch : null);
  const marketParams = new URLSearchParams(marketSearch ?? "");
  const marketView = marketParams.get("view");
  const listingId = marketParams.get("listing");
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
  const returnToResearch = onProductPage ? researchPath + researchQuery : chatUrl;
  const marketBase = "/secondhand" + researchQuery;
  const marketLink = (params: string) => marketBase + (researchQuery ? "&" : "?") + params;
  if (researchId) marketParams.set("research", researchId);
  else marketParams.delete("research");
  const marketUrl = "/secondhand" + (marketParams.size ? "?" + marketParams : "");
  const settingsUrl = "/settings" + researchQuery + (marketMode ? (researchQuery ? "&" : "?") + "from=secondhand" : "");

  const syncRoute = useCallback((resetScroll = false, resetResearch = false) => {
    const next = readRoute(route);
    const apply = () => {
      // Snapshot callbacks may run after another navigation has already won.
      if (next.path !== location.pathname || (next.path === "/secondhand" && next.marketSearch !== location.search)) return;
      setRoute(next);
      if (resetResearch) clearResearch();
      if (window.matchMedia(phoneLayout).matches) setSavedExpanded(false);
      if (resetScroll) {
        window.scrollTo(0, 0);
        document.querySelector(".app-shell")?.scrollTo(0, 0);
      }
    };
    if (next.path === "/settings") void changePage("open", apply);
    else if (route.path === "/settings") void changePage("close", apply);
    else if ((next.path === "/secondhand") !== (route.path === "/secondhand")) {
      stopPageMotion();
      apply();
    } else {
      void changePage(pageDepth(next) < pageDepth(route) ? "back" : "forward", apply);
    }
  }, [route]);

  useEffect(() => {
    const restoreRoute = () => syncRoute();
    window.addEventListener("popstate", restoreRoute);
    return () => window.removeEventListener("popstate", restoreRoute);
  }, [syncRoute]);

  function navigate(url: string, resetResearch = false) {
    if (url === location.pathname + location.search) return;
    window.history.pushState(null, "", url);
    syncRoute(true, resetResearch);
  }

  const present = useCallback((next: Research, opening = false) => {
    setResearch(next);
    if (opening) {
      if (window.matchMedia(phoneLayout).matches) setSavedExpanded(false);
      setActivity(next.activity ?? null);
    }
    setSessions((previous) => [
      { id: next.id, request: next.request, category: next.brief.category,
        shortlisted: next.candidates.filter((item) => item.on_shortlist).length },
      ...previous.filter((item) => item.id !== next.id),
    ]);
    if (location.pathname !== "/secondhand" && location.pathname !== "/settings") setLocation(next.id);
  }, []);

  useEffect(() => {
    active.current = true;
    const controller = new AbortController();
    async function restore() {
      try {
        const savedSessions = await listResearch(controller.signal);
        setSessions(savedSessions);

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
  }, [onProductPage, present]);

  async function perform(label: string, action: () => Promise<Research>, opening = false) {
    setBusy(label);
    setError("");
    try {
      const next = await action();
      if (!active.current) return null;
      if (opening && !["/secondhand", "/settings"].includes(location.pathname)) {
        const example = document.querySelector<HTMLElement>(".brief-sample")?.dataset.submittedExample;
        const motion = research ? "forward" : example === next.brief.category ? "example" : "search";
        await changePage(motion, () => present(next, true));
      } else {
        present(next, opening);
      }
      return next;
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "The request failed.");
      return null;
    } finally {
      setBusy(null);
    }
  }

  // Reattach to an existing local job without submitting a second search.
  useEffect(() => {
    if (demo || !research?.activity || research.activity.finished !== undefined) return;
    const controller = new AbortController();
    discoveryAbort.current = controller;
    const {signal} = controller;
    setBusy(searching);
    void discoverProducts(research, setActivity, true, signal).then(next => {
      if (!signal.aborted) present(next);
    }).catch(error => {
      if (signal.aborted) return;
      setError(error.message);
      setActivity(previous => previous && {...previous, failed: true, finished: Date.now()});
    }).finally(() => {
      if (discoveryAbort.current === controller) discoveryAbort.current = null;
      if (!signal.aborted) setBusy(null);
    });
    return () => {
      controller.abort();
      if (discoveryAbort.current === controller) discoveryAbort.current = null;
    };
  }, [research, present]);

  async function findProducts(current: Research) {
    const next = await perform(searching, () => discoverProducts(current, setActivity));
    if (!next) {
      setActivity(previous => previous && {...previous, failed: true, finished: previous.finished ?? Date.now()});
    } else {
      setActivity(next.activity ?? null);
    }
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
    if (marketMode) {
      if (demo || account.account) navigate(marketLink("sell=1"));
      else window.location.assign("/login?next=secondhand");
      return;
    }
    if (onSubPage) navigate(chatPath, true);
    else if (research) void changePage("back", clearResearch);
    else {
      clearResearch();
      document.getElementById("new-request")?.focus();
    }
  }

  function clearResearch() {
    if (window.matchMedia(phoneLayout).matches) setSavedExpanded(false);
    setResearch(null);
    setActivity(null);
    setError("");
    setLocation(null);
  }

  async function confirmDeleteSession() {
    const target = pendingDelete;
    if (!target || deletingId) return;
    setDeletingId(target.id);
    setDeleteError("");
    try {
      await deleteResearch(target.id);
      if (!active.current) return;
      setSessions((previous) => previous.filter((item) => item.id !== target.id));
      const urlResearchId = new URLSearchParams(window.location.search).get("research");
      const wasActive = research?.id === target.id || urlResearchId === target.id;
      if (wasActive) {
        discoveryAbort.current?.abort();
        discoveryAbort.current = null;
        clearResearch();
        if (onSubPage) navigate(chatPath, true);
      }
      setPendingDelete(null);
    } catch (problem) {
      if (active.current) {
        setDeleteError(problem instanceof Error ? problem.message : "Could not delete this conversation. Try again.");
      }
    } finally {
      if (active.current) setDeletingId(null);
    }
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

  const newLabel = marketMode ? demo || account.account ? "Sell a product" : "Sign in to sell" : "New research";
  const mode = marketMode ? "market" : "research";
  const historyItems = marketMode
    ? library.recent.map(item => ({ id: item.id, request: item.title, category: item.category }))
    : sessions;

  return (
    <div className="app-shell" data-mode={mode} onClick={event => {
      if (event.defaultPrevented || event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      const link = (event.target as Element).closest("a");
      if (!(link instanceof HTMLAnchorElement) || link.target || link.origin !== location.origin) return;
      if (link.hash || ![chatPath, "/settings", "/secondhand", "/shortlist", "/compare"].includes(link.pathname)) return;
      event.preventDefault();
      navigate(link.pathname + link.search);
    }}>
      <aside className="sidebar" data-expanded={savedExpanded} aria-label={marketMode ? "Second Hand library" : "Research library"} onKeyDown={(event) => {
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
          <button className="new-session" aria-current={onMarket && marketParams.has("sell") ? "page" : undefined} title={newLabel} aria-label={newLabel} disabled={!marketMode && !!busy} onClick={startNew}>
            <WorkspaceIcon name="plus" />
            <span className="new-session-full">{newLabel}</span>
            <span className="new-session-short">{marketMode ? "Sell" : "New"}</span>
          </button>
          <button className="saved-toggle" aria-label={marketMode ? "Second Hand history" : "Research history"} aria-expanded={savedExpanded}
            aria-controls="saved-research" onClick={() => setSavedExpanded((expanded) => !expanded)}>
            <WorkspaceIcon name="folder" />
            <span className="history-label">History</span>
            <span className="history-chevron"><WorkspaceIcon name="chevron" /></span>
          </button>
          <a className="rail-shortlist" href={marketMode ? marketLink("view=shortlist") : shortlistUrl} aria-label="Shortlist" title="Shortlist"
            aria-current={((!standalone && onShortlistPage) || (onMarket && marketView === "shortlist")) ? "page" : undefined}>
            <WorkspaceIcon name="bookmark" /><span>Shortlist</span>
          </a>
          <a className="rail-shortlist" href={marketMode ? marketLink("view=compare") : compareUrl} aria-label="Feature Comparison" title="Feature Comparison"
            aria-current={((!standalone && onComparePage) || (onMarket && marketView === "compare")) ? "page" : undefined}>
            <WorkspaceIcon name="compare" />
            <span className="rail-label-full" aria-hidden="true">Feature Comparison</span>
            <span className="rail-label-short" aria-hidden="true">Compare</span>
          </a>
        </div>
        <section className="saved-research" id="saved-research" aria-labelledby="saved-heading"
          aria-hidden={!savedExpanded} inert={!savedExpanded}>
          <div key={mode} className="saved-research-content">
            <h2 id="saved-heading">{marketMode ? "Recently viewed listings" : "Recent research"}</h2>
            {historyItems.length ? (
              <ul className="session-list">
                {historyItems.map((item) => (
                  <li key={item.id} className={marketMode ? undefined : "session-list-item"}>
                    <button type="button" className="session" aria-current={(marketMode ? listingId : research?.id) === item.id ? "true" : undefined}
                      title={item.request} disabled={!marketMode && (!!busy || deletingId === item.id)} onClick={() => {
                        if (marketMode) {
                          navigate(marketLink("listing=" + encodeURIComponent(item.id)));
                          if (window.matchMedia(phoneLayout).matches) setSavedExpanded(false);
                        } else if (onSubPage) {
                          navigate(chatPath + "?research=" + encodeURIComponent(item.id));
                          if (!onProductPage && research?.id !== item.id) {
                            void perform("Opening saved research…", () => openResearch(item.id), true);
                          }
                        } else if (research?.id !== item.id) {
                          void perform("Opening saved research…", () => openResearch(item.id), true);
                        } else if (window.matchMedia(phoneLayout).matches) setSavedExpanded(false);
                      }}>
                      <span className="session-icon"><WorkspaceIcon name={categoryIcons[item.category] ?? "folder"} /></span>
                      <span className="session-copy">
                        <span className="session-name">{item.request}</span>
                        <small>{categoryLabel(item.category)}</small>
                      </span>
                    </button>
                    {!marketMode && (
                      <button
                        type="button"
                        className="session-delete-btn"
                        aria-label={`Delete conversation: ${item.request}`}
                        title="Delete conversation"
                        disabled={deletingId === item.id}
                        onClick={(event) => {
                          event.stopPropagation();
                          setDeleteError("");
                          setPendingDelete(item as ResearchSummary);
                        }}
                      >
                        <WorkspaceIcon name="trash" />
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            ) : <p className="sidebar-empty">{marketMode ? "Open a listing to see it here." : "Saved sessions will appear here."}</p>}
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
        <header className="page-heading workspace-heading">
          {demo && <small className="demo-label">{connected ? "Connected · " + model.model : "Demo · Sample data"} · Saved in this browser</small>}
          <nav aria-label="DeciMate" className="product-nav" data-market={marketMode}>
            <a href={marketMode ? returnToResearch : chatUrl} aria-current={!marketMode ? "page" : undefined}>Research</a>
            <a href={onMarket ? marketBase : marketUrl} aria-current={marketMode ? "page" : undefined}>
              <WorkspaceIcon name="tag" />Second Hand
            </a>
          </nav>
        </header>
        {onSettingsPage && <div className="settings-stage">
          <SettingsPage status={account} researchUrl={marketMode ? marketUrl : chatUrl}
            market={marketMode} modelConnection={modelConnection} visionConnection={visionConnection} />
        </div>}
        <div className="mode-stage" hidden={onSettingsPage}>
          <div className="mode-panel market-panel" inert={!onMarket}>
            {marketSearch !== null && <SecondhandPage signedIn={demo || !!account.account} base={marketBase}
              vision={visionConnection.model && !photoConnection.checkingImages ? photoConnection.model : null}
              separate={!!separate} refreshVision={() => {
                modelConnection.retryModelStatus();
                visionConnection.retryModelStatus();
              }}
              search={marketSearch} library={library} settingsUrl={settingsUrl} navigate={navigate} />}
          </div>
          <div className="mode-panel research-panel" inert={onMarket}>
            {onShortlistPage ? <>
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
            {research && <h1 className="conversation-title">{categoryLabel(research.brief.category)} research</h1>}
            {modelError && <div className="error model-status-error">
              <p role="alert">{modelError}</p>
              <button type="button" onClick={retryModelStatus}>Check again</button>
            </div>}
            {model && !connected && research && (!demo || research.mode === "model") && <p className="notice">
              {research.mode === "model" ? "Reconnect your model" : "Connect a model"} in <a className="action-link" href={settingsUrl}>Model settings</a> for agent chat.
            </p>}
            {!research && <><p className="visually-hidden" role="status">{busy}</p>
              {error && <p role="alert" className="error">{error}</p>}</>}
            {!research && <NewResearchForm pending={busy && busy !== loadingSaved ? busy : null} busy={!!busy || model === null} modelConnected={connected} onDraft={(message) =>
              void perform("Reading your request…", async () => {
                const status = await getModelStatus();
                updateModelStatus(status);
                if (status.connected) return draftWithModel(message);
                if (connected) throw new Error("Reconnect your model in Model settings, then try again.");
                return draftResearch(message);
              }, true).then(advance)} />}

            {research && <ShoppingConversation key={research.id} research={research} modelConnected={connected} {...productActions}
              activity={activity} status={busy === savingProduct || busy === searching ? null : busy} error={error} shortlistUrl={shortlistUrl} compareUrl={compareUrl}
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
          </div>
        </div>
      </main>
      {pendingDelete && (
        <div
          className="confirm-backdrop"
          onClick={() => { if (!deletingId) { setPendingDelete(null); setDeleteError(""); } }}
          onKeyDown={(event) => {
            if (event.key === "Escape" && !deletingId) {
              setPendingDelete(null);
              setDeleteError("");
            }
          }}
        >
          <div
            className="confirm-dialog panel"
            role="alertdialog"
            aria-modal="true"
            aria-labelledby="delete-session-title"
            aria-describedby="delete-session-desc"
            onClick={(event) => event.stopPropagation()}
          >
            <h2 id="delete-session-title">Delete conversation?</h2>
            <p id="delete-session-desc">
              This will permanently remove <strong>{pendingDelete.request}</strong> and its saved research results from your history.
            </p>
            {deleteError && <p className="error" role="alert">{deleteError}</p>}
            <div className="actions confirm-actions">
              <button
                type="button"
                disabled={Boolean(deletingId)}
                autoFocus
                onClick={() => { setPendingDelete(null); setDeleteError(""); }}
              >
                Cancel
              </button>
              <button
                type="button"
                className="danger-button"
                disabled={Boolean(deletingId)}
                onClick={() => void confirmDeleteSession()}
              >
                {deletingId === pendingDelete.id ? "Deleting…" : "Delete"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
