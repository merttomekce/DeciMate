import { useCallback, useEffect, useRef, useState } from "react";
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
  autoResearchNonce?: number;
  onUpdated: () => void;
}

const SPEC_LABELS: Record<string, string> = {
  screen_size_in: "Screen",
  refresh_rate_hz: "Refresh",
  panel_type: "Panel",
  resolution_class: "Resolution",
  resolution: "Pixels",
  hdmi_2_1: "HDMI 2.1",
  vrr: "VRR",
  dolby_vision: "Dolby Vision",
  hdr_formats: "HDR",
  os: "OS",
  ram_gb: "RAM",
  storage_gb: "Storage",
  cpu: "CPU",
  gpu: "GPU",
  weight_kg: "Weight",
  battery_hours: "Battery",
  battery_mah: "Battery",
  camera_mp: "Camera",
  wireless: "Wireless",
  noise_cancelling: "ANC",
};

function formatSpecChip(key: string, val: unknown): string {
  const lbl = SPEC_LABELS[key] ?? key.replace(/_/g, " ");
  if (typeof val === "boolean") return `${lbl}: ${val ? "Yes" : "No"}`;
  if (key === "screen_size_in") return `${lbl}: ${val}"`;
  if (key === "refresh_rate_hz") return `${lbl}: ${val} Hz`;
  if (key === "ram_gb" || key === "storage_gb") return `${lbl}: ${val} GB`;
  if (key === "weight_kg") return `${lbl}: ${val} kg`;
  return `${lbl}: ${String(val)}`;
}

function formatPrice(value: number, currency: string): string {
  try {
    return `${value.toLocaleString("tr-TR", { maximumFractionDigits: 0 })} ${currency}`;
  } catch {
    return `${value} ${currency}`;
  }
}

export function ProductResultsPanel({
  sessionId,
  briefConfirmed,
  grouped,
  evidence,
  suggestions,
  blockers,
  latestRun,
  autoResearchNonce = 0,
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
  const lastAutoNonceRef = useRef(0);

  useEffect(() => {
    return () => {
      stopRef.current?.();
    };
  }, [sessionId]);

  const allCandidates = [...grouped.shortlist, ...grouped.pending, ...grouped.eliminated];
  const selected = allCandidates.find((c) => c.id === selectedId) ?? null;
  const pendingSuggestions = suggestions.filter((s) => s.status === "proposed");

  const runTask = useCallback(
    async (
      task: "initial_research" | "add_urls" | "refresh_prices" | "investigate",
      urls: string[] = [],
      candidateIds: string[] = [],
    ) => {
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
    },
    [onUpdated, sessionId],
  );

  useEffect(() => {
    if (autoResearchNonce > 0 && autoResearchNonce !== lastAutoNonceRef.current && briefConfirmed && !running) {
      lastAutoNonceRef.current = autoResearchNonce;
      void runTask("initial_research");
    }
  }, [autoResearchNonce, briefConfirmed, running, runTask]);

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

  const renderCard = (c: Candidate) => {
    const specEntries = Object.entries(c.specs || {})
      .filter(([k, s]) => k !== "price_try" && k !== "brand" && s.value !== null && s.value !== undefined)
      .slice(0, 5);
    const hardChecks = (c.checks || []).filter((ch) => ch.kind === "hard");
    const hardPassed = hardChecks.filter((ch) => ch.verdict === "satisfied").length;
    const prefPassed = (c.checks || []).filter((ch) => ch.kind === "preference" && ch.verdict === "satisfied").length;

    return (
      <article
        key={c.id}
        className={`candidate-card state-${c.state} ${selectedId === c.id ? "candidate-selected" : ""}`}
      >
        <div className="row space-between wrap gap-sm">
          <div className="row gap-sm">
            {c.image_url && (
              <img src={c.image_url} alt={c.name} className="candidate-thumb" loading="lazy" />
            )}
            <div className="stack gap-xs">
              <div>
                <button type="button" className="link-btn" onClick={() => setSelectedId(selectedId === c.id ? null : c.id)}>
                  <strong>{c.name}</strong>
                </button>{" "}
                <span className={`badge state-badge-${c.state}`}>
                  {c.state === "shortlisted" ? "SHORTLISTED" : c.state === "active" ? "VIABLE" : c.state.toUpperCase()}
                </span>
              </div>
              <div className="small muted row gap-sm wrap">
                {(c.brand || c.model) && (
                  <span>{[c.brand, c.model].filter(Boolean).join(" · ")}</span>
                )}
                {c.price && (
                  <span className="price-pill">
                    <strong>{formatPrice(c.price.value, c.price.currency)}</strong>
                    {c.price.seller ? ` · ${c.price.seller}` : ""}
                    {c.price.stale ? <span className="msg-warn ml-sm">Stale price</span> : null}
                  </span>
                )}
              </div>
            </div>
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

        {specEntries.length > 0 && (
          <div className="spec-chips mt-xs">
            {specEntries.map(([k, s]) => (
              <span key={k} className={`spec-chip ${s.status === "conflicting" ? "spec-chip-conflict" : ""}`}>
                {s.status === "conflicting" ? `${SPEC_LABELS[k] ?? k}: conflicting` : formatSpecChip(k, s.value)}
              </span>
            ))}
          </div>
        )}

        <div className="row space-between wrap gap-xs mt-xs small muted">
          <span>
            {hardChecks.length > 0 ? `${hardPassed}/${hardChecks.length} mandatory checks matched` : ""}
            {prefPassed > 0 ? ` · ${prefPassed} preference(s) matched` : ""}
            {c.state_reason ? ` · ${c.state_reason}` : ""}
          </span>
          {c.sources && c.sources.length > 0 && (
            <span className="source-links row gap-xs wrap">
              {c.sources.slice(0, 3).map((src) => (
                <a key={src.url} href={src.url} target="_blank" rel="noreferrer">
                  {src.label} ↗
                </a>
              ))}
            </span>
          )}
        </div>
      </article>
    );
  };

  return (
    <section className="card workspace-results stack gap-md" aria-label="Product results">
      <div className="row space-between wrap gap-sm">
        <div>
          <h2>Product Results</h2>
          <div className="muted small">
            Automatically searches configured product sources once requirements are confirmed.
          </div>
        </div>
        <div className="row gap-xs wrap">
          <button type="button" onClick={() => void runTask("initial_research")} disabled={!briefConfirmed || running}>
            {running ? "Discovering Products…" : allCandidates.length > 0 ? "Re-run Discovery" : "Discover Products"}
          </button>
          <button type="button" className="btn-secondary" onClick={() => void runTask("refresh_prices")} disabled={!briefConfirmed || running}>
            Refresh Prices
          </button>
          {latestRun && <span className="muted small">Last run: {latestRun.status}</span>}
        </div>
      </div>

      {!briefConfirmed && (
        <p className="msg-warn">Confirm your requirements above to start automated product discovery.</p>
      )}

      {progress.length > 0 && (
        <div className="hint-box small">
          <strong>Discovery Progress</strong>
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
          <div className="row space-between wrap gap-sm">
            <div className="row gap-sm">
              {selected.image_url && (
                <img src={selected.image_url} alt={selected.name} className="candidate-thumb" />
              )}
              <div>
                <h3>
                  {selected.name} ({selected.state.toUpperCase()})
                </h3>
                {(selected.brand || selected.model) && (
                  <div className="small muted">{[selected.brand, selected.model].filter(Boolean).join(" · ")}</div>
                )}
              </div>
            </div>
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

          {selected.offers && selected.offers.length > 0 && (
            <div className="small">
              <strong>Seller Offers:</strong>
              <ul>
                {selected.offers.map((o, i) => (
                  <li key={`${o.seller}-${o.price}-${i}`}>
                    <strong>{formatPrice(o.price, o.currency)}</strong> — {o.seller ?? "Retailer"}
                    {o.stale ? " [Stale]" : ""}
                    {o.url && (
                      <>
                        {" · "}
                        <a href={o.url} target="_blank" rel="noreferrer">
                          View offer ↗
                        </a>
                      </>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          )}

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
            <strong>Verified Evidence &amp; Sources:</strong>
            <ul>
              {evidence
                .filter((e) => e.candidate_id === selected.id)
                .map((e) => (
                  <li key={e.id}>
                    <code>{e.key}</code> = {String(e.value)} {e.unit ?? ""} ·{" "}
                    {e.source_url ? (
                      <a href={e.source_url} target="_blank" rel="noreferrer">
                        {e.source_name || "source"} ↗
                      </a>
                    ) : (
                      "user provided"
                    )}{" "}
                    · {new Date(e.retrieved_at).toLocaleString()}
                    {e.time_sensitive ? ` [${e.freshness}]` : ""}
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
          <summary className="small">Optional: Add Specific Product URL or Name</summary>
          <div className="stack gap-xs mt-xs">
            <form
              onSubmit={(e) => {
                e.preventDefault();
                const urls = urlInput.split(/\s+/).map((u) => u.trim()).filter(Boolean);
                if (urls.length) {
                  setUrlInput("");
                  void runTask("add_urls", urls);
                }
              }}
              className="row gap-xs wrap"
            >
              <input
                className="grow"
                value={urlInput}
                onChange={(e) => setUrlInput(e.target.value)}
                placeholder="Optional product URL to evaluate..."
                disabled={running}
              />
              <button type="submit" className="btn-xs btn-secondary" disabled={running || !urlInput.trim()}>
                Check URL
              </button>
            </form>
            <form onSubmit={addCandidate} className="row gap-xs">
              <input value={manualName} onChange={(e) => setManualName(e.target.value)} placeholder="Product name (e.g. LG 55C4)" required />
              <button type="submit" className="btn-xs" disabled={busy}>
                Add Candidate
              </button>
            </form>
          </div>
        </details>
      )}

      {error && <p className="msg-err">{error}</p>}
    </section>
  );
}
