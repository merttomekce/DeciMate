import { useEffect, useRef, useState } from "react";
import { api, ApiError, streamResearchRun } from "../api/client";
import type {
  BlockerReport,
  Candidate,
  EvidenceItem,
  ResearchRun,
  ResultsGrouped,
  Suggestion,
  UserRunProgressEvent,
} from "../api/types";
import { PendingDetailPanel } from "./PendingDetailPanel";

interface Props {
  sessionId: string;
  briefConfirmed: boolean;
  grouped: ResultsGrouped;
  evidence: EvidenceItem[];
  suggestions: Suggestion[];
  blockers: BlockerReport;
  latestRun?: ResearchRun | null;
  onUpdated: () => void;
}

export function ProductResultsPanel({
  sessionId,
  briefConfirmed,
  grouped,
  evidence,
  suggestions,
  blockers,
  latestRun,
  onUpdated,
}: Props) {
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [urlInput, setUrlInput] = useState("");
  const [manualName, setManualName] = useState("");
  const [running, setRunning] = useState(false);
  const [progress, setProgress] = useState<UserRunProgressEvent[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const stopRef = useRef<(() => void) | null>(null);

  useEffect(() => {
    return () => {
      stopRef.current?.();
    };
  }, [sessionId]);

  const allCandidates = [...grouped.shortlist, ...grouped.pending, ...grouped.eliminated];
  const selected = allCandidates.find((c) => c.id === selectedId) ?? null;
  const pendingSuggestions = suggestions.filter((s) => s.status === "proposed");

  async function runTask(
    task: "initial_research" | "add_urls" | "refresh_prices" | "investigate",
    urls: string[] = [],
    candidateIds: string[] = [],
  ) {
    setError(null);
    setProgress([]);
    setRunning(true);
    try {
      const run = await api.startResearch(sessionId, task, urls, candidateIds);
      stopRef.current?.();
      stopRef.current = streamResearchRun(
        sessionId,
        run.id,
        (ev) => setProgress((prev) => [...prev, ev]),
        () => {
          setRunning(false);
          onUpdated();
        },
        (msg) => {
          setRunning(false);
          setError(msg);
          onUpdated();
        },
      );
    } catch (err) {
      setRunning(false);
      setError(err instanceof ApiError ? err.message : "Could not start research.");
    }
  }

  async function decide(cid: string, action: "shortlist" | "unshortlist" | "eliminate" | "reopen") {
    let reason = "";
    if (action === "eliminate") {
      const r = window.prompt("Optional reason for excluding this product:") ?? "";
      reason = r.trim();
    }
    setBusy(true);
    setError(null);
    try {
      await api.decideCandidate(sessionId, cid, { action, reason });
      onUpdated();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Action failed.");
    } finally {
      setBusy(false);
    }
  }

  async function reverseLast(eventId: string) {
    setBusy(true);
    setError(null);
    try {
      await api.reverseDecision(sessionId, eventId, "Reversed by user");
      onUpdated();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Undo failed.");
    } finally {
      setBusy(false);
    }
  }

  async function resolveSuggestion(id: string, approve: boolean) {
    setBusy(true);
    setError(null);
    try {
      if (approve) await api.approveSuggestion(sessionId, id);
      else await api.rejectSuggestion(sessionId, id);
      onUpdated();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not resolve suggestion.");
    } finally {
      setBusy(false);
    }
  }

  async function addCandidate(e: React.FormEvent) {
    e.preventDefault();
    if (!manualName.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await api.addCandidate(sessionId, { name: manualName.trim() });
      setManualName("");
      onUpdated();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to add candidate.");
    } finally {
      setBusy(false);
    }
  }

  const renderCard = (c: Candidate) => (
    <article
      key={c.id}
      className={`candidate-card state-${c.state} ${selectedId === c.id ? "candidate-selected" : ""}`}
    >
      <div className="row space-between wrap gap-sm">
        <div>
          <button type="button" className="link-btn" onClick={() => setSelectedId(selectedId === c.id ? null : c.id)}>
            <strong>{c.name}</strong>
          </button>{" "}
          <span className={`badge state-badge-${c.state}`}>
            {c.state === "shortlisted" ? "SHORTLISTED" : c.state === "active" ? "VIABLE" : c.state.toUpperCase()}
          </span>
          {c.price && (
            <span className="ml-sm small">
              {c.price.value} {c.price.currency}
              {c.price.stale ? <span className="msg-warn ml-sm">Stale price — refresh needed</span> : null}
            </span>
          )}
        </div>
        <div className="row gap-xs">
          <button type="button" className="btn-xs btn-secondary" onClick={() => setSelectedId(selectedId === c.id ? null : c.id)}>
            {selectedId === c.id ? "Hide Details" : "Inspect"}
          </button>
          {c.state === "active" && (
            <button type="button" className="btn-xs" onClick={() => decide(c.id, "shortlist")} disabled={busy}>
              Pin to Shortlist
            </button>
          )}
          {c.state === "shortlisted" && (
            <button type="button" className="btn-xs btn-secondary" onClick={() => decide(c.id, "unshortlist")} disabled={busy}>
              Unpin
            </button>
          )}
          {c.state !== "eliminated" && (
            <button type="button" className="btn-xs btn-danger" onClick={() => decide(c.id, "eliminate")} disabled={busy}>
              Exclude
            </button>
          )}
          {c.state === "eliminated" && (
            <button type="button" className="btn-xs" onClick={() => decide(c.id, "reopen")} disabled={busy}>
              Reopen
            </button>
          )}
        </div>
      </div>
      {c.state_reason && <div className="small muted mt-xs">{c.state_reason}</div>}
    </article>
  );

  return (
    <section className="card workspace-results stack gap-md" aria-label="Product results">
      <div className="row space-between wrap gap-sm">
        <h2>Product Results</h2>
        <div className="row gap-xs wrap">
          <button type="button" onClick={() => void runTask("initial_research")} disabled={!briefConfirmed || running}>
            {running ? "Researching…" : "Start Research"}
          </button>
          <button type="button" className="btn-secondary" onClick={() => void runTask("refresh_prices")} disabled={!briefConfirmed || running}>
            Refresh Prices
          </button>
          {latestRun && <span className="muted small">Last run: {latestRun.status}</span>}
        </div>
      </div>

      {!briefConfirmed && (
        <p className="msg-warn">Confirm your requirements above before starting product research.</p>
      )}

      <form
        onSubmit={(e) => {
          e.preventDefault();
          const urls = urlInput.split(/\s+/).map((u) => u.trim()).filter(Boolean);
          if (urls.length) void runTask("add_urls", urls);
        }}
        className="row gap-xs wrap"
      >
        <input
          className="grow"
          value={urlInput}
          onChange={(e) => setUrlInput(e.target.value)}
          placeholder="Add a product URL to research (e.g. https://www.teknosa.com/...)"
          disabled={!briefConfirmed || running}
        />
        <button type="submit" className="btn-secondary" disabled={!briefConfirmed || running || !urlInput.trim()}>
          Add URL
        </button>
      </form>

      {progress.length > 0 && (
        <div className="hint-box small">
          <strong>Research Progress</strong>
          <ul>
            {progress.map((p) => (
              <li key={p.id}>{p.message}</li>
            ))}
          </ul>
        </div>
      )}

      {blockers.exhausted && (
        <div className="msg-warn">
          <strong>{blockers.message}</strong>
          <ul>
            {blockers.blockers.map((b) => (
              <li key={b.requirement_id}>
                {b.label} — eliminated {b.eliminated_candidates} candidate(s)
              </li>
            ))}
          </ul>
        </div>
      )}

      {pendingSuggestions.length > 0 && (
        <div className="hint-box stack gap-xs">
          <strong>Trade-off Suggestions (Your Decision Needed)</strong>
          {pendingSuggestions.map((s) => {
            const cname = allCandidates.find((c) => c.id === s.candidate_id)?.name ?? s.candidate_id;
            return (
              <div key={s.id} className="row space-between gap-sm wrap">
                <span className="small">
                  <strong>{cname}:</strong> {s.rationale}
                </span>
                <div className="row gap-xs">
                  <button type="button" className="btn-xs btn-danger" onClick={() => resolveSuggestion(s.id, true)} disabled={busy}>
                    Exclude
                  </button>
                  <button type="button" className="btn-xs btn-secondary" onClick={() => resolveSuggestion(s.id, false)} disabled={busy}>
                    Keep
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Shortlist directly followed by Pending */}
      <div className="stack gap-sm">
        <h3>Shortlist ({grouped.shortlist.length})</h3>
        {grouped.shortlist.length === 0 ? (
          <p className="muted small">No shortlisted or verified viable products yet.</p>
        ) : (
          grouped.shortlist.map(renderCard)
        )}
      </div>

      <div className="stack gap-sm">
        <h3>Pending Verification ({grouped.pending.length})</h3>
        {grouped.pending.length === 0 ? (
          <p className="muted small">No products waiting on missing or conflicting information.</p>
        ) : (
          grouped.pending.map(renderCard)
        )}
      </div>

      {selected && selected.state === "pending" && (
        <PendingDetailPanel
          sessionId={sessionId}
          candidate={selected}
          onClose={() => setSelectedId(null)}
          onRequestResearch={(cid) => runTask("investigate", [], [cid])}
          onUpdated={onUpdated}
        />
      )}

      {selected && selected.state !== "pending" && (
        <div className="detail-drawer" role="region" aria-label={`Details for ${selected.name}`}>
          <div className="row space-between">
            <h3>
              {selected.name} ({selected.state.toUpperCase()})
            </h3>
            <div className="row gap-xs">
              {selected.reversible_event_id && (
                <button type="button" className="btn-xs btn-secondary" onClick={() => reverseLast(selected.reversible_event_id!)} disabled={busy}>
                  Undo Last Decision
                </button>
              )}
              <button type="button" className="btn-xs btn-secondary" onClick={() => setSelectedId(null)}>
                Close
              </button>
            </div>
          </div>
          <p className="small">{selected.state_reason}</p>
          {selected.checks && selected.checks.length > 0 && (
            <ul className="small">
              {selected.checks.map((ch) => (
                <li key={ch.requirement_id}>
                  <strong>{ch.label}</strong> ({ch.kind}): {ch.verdict} — {ch.detail}
                </li>
              ))}
            </ul>
          )}
          <div className="small muted">
            <strong>Evidence:</strong>
            <ul>
              {evidence
                .filter((e) => e.candidate_id === selected.id)
                .map((e) => (
                  <li key={e.id}>
                    <code>{e.key}</code> = {String(e.value)} {e.unit ?? ""} ·{" "}
                    {e.source_url ? (
                      <a href={e.source_url} target="_blank" rel="noreferrer">
                        source
                      </a>
                    ) : (
                      "user provided"
                    )}{" "}
                    · {new Date(e.retrieved_at).toLocaleString()}
                    {e.time_sensitive ? ` [${e.freshness}]` : ""}
                    {e.passage ? ` — “${e.passage}”` : ""}
                  </li>
                ))}
            </ul>
          </div>
        </div>
      )}

      {grouped.eliminated.length > 0 && (
        <details>
          <summary className="small">Eliminated Products ({grouped.eliminated.length}) — History &amp; Reasons Preserved</summary>
          <div className="stack gap-xs mt-xs">{grouped.eliminated.map(renderCard)}</div>
        </details>
      )}

      {briefConfirmed && (
        <details>
          <summary className="small">+ Add Candidate Manually</summary>
          <form onSubmit={addCandidate} className="row gap-xs mt-xs">
            <input value={manualName} onChange={(e) => setManualName(e.target.value)} placeholder="Product name (e.g. LG 55C4)" required />
            <button type="submit" className="btn-xs" disabled={busy}>
              Add Candidate
            </button>
          </form>
        </details>
      )}

      {error && <p className="msg-err">{error}</p>}
    </section>
  );
}
