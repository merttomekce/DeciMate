import { useCallback, useEffect, useRef, useState } from "react";

import { AccountPage, accountHref, WorkspaceAccount } from "./AccountPage";
import { AgentAnalysisPanel } from "./AgentAnalysisPanel";
import { CandidateDetails } from "./CandidateDetails";
import { DecisionMap } from "./DecisionMap";
import { ModelConnectionPanel } from "./ModelConnectionPanel";
import { draftWithModel, runWithModel, type ModelStatus } from "./agentModel";
import { getAccountStatus, type AccountStatus } from "./localAccount";
import {
  BuyingBriefForm, fieldsFor, ManualCandidateForm, ModelSourcesForm, NewResearchForm, toBrief, type BriefFields,
} from "./ResearchForms";
import { CandidateComparison, DecisionSummary, ResearchHistory } from "./ResearchViews";
import { WorkspaceIcon } from "./WorkspaceIcon";
import {
  addCandidate, categoryLabel, draftResearch, listResearch, openResearch, runResearch, saveBrief,
  saveDecision, saveSelection, type Research, type ResearchSummary,
} from "./research";
import "./styles.css";

const views = [
  ["brief", "Brief"],
  ["candidates", "Products"],
  ["compare", "Compare"],
  ["decision", "Choice"],
  ["history", "History"],
] as const;
const loadingSaved = "Loading saved research…";
const phoneLayout = "(max-width: 740px)";

type View = (typeof views)[number][0];
const categoryIcons = {
  television: "television",
  laptop: "laptop",
  monitor: "television",
  headphones: "headphones",
  smartphone: "smartphone",
  other: "folder",
} as const satisfies Record<ResearchSummary["category"], Parameters<typeof WorkspaceIcon>[0]["name"]>;
type UpdateOptions = { opening?: boolean; syncBrief?: boolean; destination?: View };

function setLocation(id: string | null, view?: View) {
  const url = new URL(window.location.href);
  if (id) url.searchParams.set("research", id);
  else url.searchParams.delete("research");
  if (view && id) url.searchParams.set("view", view);
  else if (!id) url.searchParams.delete("view");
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
    if (!account) return;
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
  const pageHeading = useRef<HTMLElement>(null);
  const candidatePanel = useRef<HTMLElement>(null);
  const [savedExpanded, setSavedExpanded] = useState(false);
  const [sessions, setSessions] = useState<ResearchSummary[]>([]);
  const [research, setResearch] = useState<Research | null>(null);
  const [fields, setFields] = useState<BriefFields | null>(null);
  const [view, setView] = useState<View>("brief");
  const [candidateId, setCandidateId] = useState<string | null>(null);
  const [compareIds, setCompareIds] = useState<string[]>([]);
  const [busy, setBusy] = useState<string | null>(loadingSaved);
  const [error, setError] = useState("");
  const [progress, setProgress] = useState<string[]>([]);
  const [model, setModel] = useState<ModelStatus | null>(null);
  const active = useRef(false);

  const present = useCallback((next: Research, options: UpdateOptions = {}) => {
    setResearch(next);
    if (options.opening || options.syncBrief) setFields(fieldsFor(next.brief));
    setCandidateId((previous) =>
      (!options.opening && next.candidates.some((item) => item.id === previous) ? previous : null)
      ?? next.selection ?? next.candidates[0]?.id ?? null,
    );
    const url = new URL(window.location.href);
    const bookmarked = url.searchParams.get("research") === next.id ? url.searchParams.get("view") : null;
    let destination = options.destination;
    if (options.opening) {
      if (window.matchMedia(phoneLayout).matches) setSavedExpanded(false);
      setCompareIds([]);
      setProgress([]);
      const permitted = views.find(([key]) => key === bookmarked)?.[0];
      destination ??= permitted && (permitted === "brief" || next.confirmed)
        ? permitted : next.candidates.length ? "candidates" : "brief";
    }
    if (destination) setView(destination);
    setSessions((previous) => [
      { id: next.id, request: next.request, category: next.brief.category },
      ...previous.filter((item) => item.id !== next.id),
    ]);
    setLocation(next.id, destination);
  }, []);

  useEffect(() => {
    active.current = true;
    const controller = new AbortController();
    async function restore() {
      try {
        setSessions(await listResearch(controller.signal));
        const id = new URLSearchParams(window.location.search).get("research");
        if (id) present(await openResearch(id, controller.signal), { opening: true });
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

  async function perform(label: string, action: () => Promise<Research>, options: UpdateOptions = {}) {
    setBusy(label);
    setError("");
    try {
      const next = await action();
      if (!active.current) return null;
      present(next, options);
      return next;
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "The request failed.");
      return null;
    } finally {
      setBusy(null);
    }
  }

  function navigate(destination: View) {
    setView(destination);
    setLocation(research?.id ?? null, destination);
    const heading = pageHeading.current;
    if (heading && window.matchMedia(phoneLayout).matches && heading.getBoundingClientRect().bottom < 0) {
      heading.scrollIntoView({ block: "start" });
    }
  }

  function startNew() {
    if (window.matchMedia(phoneLayout).matches) setSavedExpanded(false);
    setResearch(null);
    setFields(null);
    setCandidateId(null);
    setCompareIds([]);
    setProgress([]);
    setError("");
    setView("brief");
    setLocation(null);
  }

  function openCandidate(id: string) {
    setCandidateId(id);
    navigate("candidates");
  }

  function inspectCandidate(id: string) {
    setCandidateId(id);
    if (window.matchMedia(phoneLayout).matches) {
      window.requestAnimationFrame(() => {
        const panel = candidatePanel.current;
        panel?.focus({ preventScroll: true });
        panel?.scrollIntoView({ block: "start" });
      });
    }
  }

  const candidate = research?.candidates.find((item) => item.id === candidateId);
  const modelResearch = research?.mode === "model";
  const connected = model?.connected === true;
  const savedBrief = research?.confirmed && fields && JSON.stringify(toBrief(fields)) === JSON.stringify(research.brief);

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
                          void perform("Opening saved research…", () => openResearch(item.id), { opening: true });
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
        <header className="page-heading workspace-heading" ref={pageHeading}>
          {research && <div>
            <h1>{categoryLabel(research.brief.category)} research</h1>
            <p>{research.request}</p>
          </div>}
          <div className="workspace-controls">
            <span className="workspace-label">
              {research ? (modelResearch ? "Model research" : "Demo research") : connected ? "Model connected" : "Demo workspace"}
            </span>
          </div>
        </header>
        <p className={busy === loadingSaved ? "visually-hidden" : "live-status"} role="status">{busy}</p>
        {error && <p role="alert" className="error">{error}</p>}
        <ModelConnectionPanel status={model} onStatus={setModel} canSaveProfiles={!!account.account} />

        {!research && <NewResearchForm busy={!!busy || model === null} modelConnected={connected} onDraft={(message) =>
          void perform("Drafting brief…", () => connected ? draftWithModel(message) : draftResearch(message),
            { opening: true, destination: "brief" })} />}

        {research && fields && (
          <>
            {!modelResearch && connected && <p className="notice">This session uses demo data. Start new research to use the connected model.</p>}
            <nav className="stage-nav" aria-label="Research stages">
              {views.map(([key, label]) => (
                <button key={key} aria-current={view === key ? "page" : undefined}
                  disabled={(key !== "brief" && !research.confirmed)
                    || ((key === "compare" || key === "decision") && !research.candidates.length)}
                  onClick={() => navigate(key)}><WorkspaceIcon name={key} /><span>{label}</span></button>
              ))}
            </nav>

            {view === "brief" && <>
              <BuyingBriefForm research={research} fields={fields} busy={!!busy}
                allowDemo={!modelResearch && model?.connected === false} onChange={setFields}
                onSave={(brief) => void perform("Saving brief…", () => saveBrief(research.id, brief), { syncBrief: true })}
                onRun={() => {
                  setProgress([]);
                  void perform("Running demo research…", () =>
                    runResearch(research.id, (message) => setProgress((previous) => [...previous, message])),
                  { destination: "candidates" });
                }}
                onCandidates={() => navigate("candidates")}
                progress={progress}
              />
              {modelResearch && research.confirmed && <ModelSourcesForm key={research.id}
                busy={!!busy} connected={connected} briefSaved={!!savedBrief} onRun={async (sources) =>
                  (await perform("Researching sources with model…", () => runWithModel(research.id, sources),
                    { destination: "candidates" })) !== null}
              />}
            </>}

            {view === "candidates" && (
              <div className="candidate-workspace">
                <section className="panel product-list-panel">
                  <div className="section-head">
                    <h2>Products</h2>
                    <small>{research.candidates.length} found</small>
                  </div>
                  {research.candidates.length ? (
                    <ul className="candidate-list" aria-label="Candidates">
                      {research.candidates.map((item) => <li key={item.id}>
                        <button aria-pressed={candidateId === item.id} aria-controls="selected-product"
                          onClick={() => inspectCandidate(item.id)}>
                          <span>{item.name}</span><span className={"state " + item.status}>{item.status}</span>
                        </button>
                      </li>)}
                    </ul>
                  ) : <p className="empty">{modelResearch
                    ? "Add product sources from the brief to find candidates with the model."
                    : "Add a product from a source you checked, or run the TV or laptop demo from the brief."}</p>}
                </section>
                {candidate && <section className="candidate-selection" id="selected-product" ref={candidatePanel}
                  tabIndex={-1} aria-label={candidate.name}>
                  <CandidateDetails
                    key={candidate.id} candidate={candidate} researchId={research.id} busy={!!busy}
                    selected={research.selection === candidate.id}
                    onDecide={(action, reason) => void perform("Saving decision…", () =>
                      saveDecision(research.id, candidate.id, action, reason))}
                    onSelect={() => void perform("Saving final choice…", () =>
                      saveSelection(research.id, research.selection === candidate.id ? null : candidate.id))}
                  />
                </section>}
                {!!research.candidates.length && <section className="panel map-panel">
                  <div className="section-head"><h2>Decision map</h2></div>
                  <DecisionMap key={research.id + ":" + research.candidates.length}
                    research={research} selected={candidateId} onSelect={inspectCandidate} />
                  {!!progress.length && <details className="job-progress">
                    <summary>Research progress</summary><ul>{progress.map((message) => <li key={message}>{message}</li>)}</ul>
                  </details>}
                </section>}
                {!modelResearch && <div className="candidate-add">
                  <ManualCandidateForm key={research.id} busy={!!busy} onAdd={async (input) => {
                    const next = await perform("Saving candidate…", () => addCandidate(research.id, input));
                    if (next) setCandidateId(next.candidates.at(-1)?.id ?? null);
                    return next !== null;
                  }} />
                </div>}
              </div>
            )}

            {view === "compare" && <CandidateComparison
              candidates={research.candidates} selectedIds={compareIds} onOpen={openCandidate}
              onToggle={(id) => setCompareIds((ids) => ids.includes(id) ? ids.filter((item) => item !== id) : [...ids, id])}
            />}
            {view === "decision" && <>
              <AgentAnalysisPanel
                key={research.id}
                research={research} connected={connected}
                onUpdate={(next) => setResearch((current) => current === research ? next : current)}
              />
              <DecisionSummary research={research} busy={!!busy} onOpen={openCandidate}
                onChoose={(id) => void perform("Saving final choice…", () => saveSelection(research.id, id))}
              />
            </>}
            {view === "history" && <ResearchHistory key={research.id} research={research} />}
          </>
        )}
      </main>
    </div>
  );
}
