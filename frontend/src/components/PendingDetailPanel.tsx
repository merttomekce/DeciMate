import { useState } from "react";
import { api, ApiError } from "../api/client";
import type { Candidate } from "../api/types";

interface Props {
  sessionId: string;
  candidate: Candidate;
  onClose: () => void;
  onRequestResearch: (candidateId: string) => Promise<void>;
  onUpdated: () => void;
}

export function PendingDetailPanel({
  sessionId,
  candidate,
  onClose,
  onRequestResearch,
  onUpdated,
}: Props) {
  const details = candidate.pending_details;
  const firstReq = details?.unresolved_requirements[0];
  const [infoMode, setInfoMode] = useState<"claim" | "url">("claim");
  const [attrKey, setAttrKey] = useState(firstReq?.attribute ?? "price_try");
  const [claimVal, setClaimVal] = useState("");
  const [sourceUrl, setSourceUrl] = useState("");
  const [excludeReason, setExcludeReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleResearch() {
    setBusy(true);
    setError(null);
    try {
      await onRequestResearch(candidate.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not start additional research.");
    } finally {
      setBusy(false);
    }
  }

  async function handleProvideInfo(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (infoMode === "url") {
        if (!sourceUrl.trim()) return;
        await api.startResearch(sessionId, "add_urls", [sourceUrl.trim()], [candidate.id]);
        setSourceUrl("");
      } else {
        if (!claimVal.trim()) return;
        await api.addEvidence(sessionId, candidate.id, {
          kind: attrKey === "price_try" ? "offer" : "spec",
          key: attrKey,
          value: claimVal.trim(),
          source_type: "user_provided",
          source_url: sourceUrl.trim() || undefined,
          passage: `User provided ${attrKey}: ${claimVal.trim()}`,
        });
        setClaimVal("");
        setSourceUrl("");
      }
      onUpdated();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not record provided information.");
    } finally {
      setBusy(false);
    }
  }

  async function handleExclude() {
    setBusy(true);
    setError(null);
    try {
      await api.decideCandidate(sessionId, candidate.id, {
        action: "eliminate",
        reason: excludeReason.trim(),
      });
      onClose();
      onUpdated();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not exclude candidate.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="detail-drawer" role="region" aria-label={`Pending inspection for ${candidate.name}`}>
      <div className="row space-between">
        <div>
          <h3>Pending Inspection: {candidate.name}</h3>
          <p className="muted small">
            {details?.summary ?? candidate.state_reason}
          </p>
        </div>
        <button type="button" className="btn-xs btn-secondary" onClick={onClose}>
          Close
        </button>
      </div>

      <p className="small">
        Additional research can help resolve this uncertainty:{" "}
        <strong>{details?.can_resolve_via_research ? "Yes" : "Manual input recommended"}</strong>
      </p>

      {details && details.unresolved_requirements.length > 0 && (
        <div className="stack gap-xs">
          <strong>Unverified Requirements &amp; Conflicting Evidence</strong>
          {details.unresolved_requirements.map((u) => (
            <div key={u.requirement_id} className="hint-box stack gap-xs">
              <div>
                <strong>{u.label}</strong> — <span className="badge state-badge-pending">{u.issue_type}</span>
              </div>
              <div className="small">{u.detail}</div>
              {u.observed_values.length > 0 && (
                <div className="small muted">Observed values: {u.observed_values.map(String).join(" | ")}</div>
              )}
              {u.evidence.length > 0 && (
                <ul className="small muted">
                  {u.evidence.map((ev) => (
                    <li key={ev.id}>
                      {String(ev.value)} {ev.unit ?? ""} ({ev.source_type}) —{" "}
                      {ev.source_url ? (
                        <a href={ev.source_url} target="_blank" rel="noreferrer">
                          source
                        </a>
                      ) : (
                        "user supplied"
                      )}{" "}
                      · checked {new Date(ev.retrieved_at).toLocaleString()}
                      {ev.passage ? ` — “${ev.passage}”` : ""}
                    </li>
                  ))}
                </ul>
              )}
              <div className="small muted">Suggested next step: {u.recommended_action}</div>
            </div>
          ))}
        </div>
      )}

      <div className="stack gap-sm mt-sm">
        <div className="row gap-sm wrap">
          <button type="button" onClick={handleResearch} disabled={busy}>
            Request Additional Research
          </button>
          <button type="button" className="btn-secondary" onClick={onClose} disabled={busy}>
            Keep in Pending
          </button>
        </div>

        <form onSubmit={handleProvideInfo} className="hint-box stack gap-xs">
          <strong>Provide Missing Information or Source URL</strong>
          <div className="row gap-md small">
            <label>
              <input type="radio" checked={infoMode === "claim"} onChange={() => setInfoMode("claim")} /> Enter verified value
            </label>
            <label>
              <input type="radio" checked={infoMode === "url"} onChange={() => setInfoMode("url")} /> Submit source URL to extract
            </label>
          </div>
          {infoMode === "claim" ? (
            <div className="row gap-xs wrap">
              <select value={attrKey} onChange={(e) => setAttrKey(e.target.value)}>
                {(details?.unresolved_requirements ?? []).map((u) => (
                  <option key={u.requirement_id} value={u.attribute}>
                    {u.label} ({u.attribute})
                  </option>
                ))}
                <option value="price_try">Price (TRY)</option>
                <option value="screen_size_in">Screen size (in)</option>
              </select>
              <input value={claimVal} onChange={(e) => setClaimVal(e.target.value)} placeholder="Value (e.g. 28500 or 55)" required />
              <input value={sourceUrl} onChange={(e) => setSourceUrl(e.target.value)} placeholder="Source URL (optional)" />
              <button type="submit" className="btn-xs" disabled={busy}>
                Save Value
              </button>
            </div>
          ) : (
            <div className="row gap-xs wrap">
              <input className="grow" value={sourceUrl} onChange={(e) => setSourceUrl(e.target.value)} placeholder="https://..." required />
              <button type="submit" className="btn-xs" disabled={busy}>
                Extract URL
              </button>
            </div>
          )}
        </form>

        <div className="row gap-xs wrap">
          <input
            className="grow"
            value={excludeReason}
            onChange={(e) => setExcludeReason(e.target.value)}
            placeholder="Optional reason to exclude manually..."
          />
          <button type="button" className="btn-danger btn-xs" onClick={handleExclude} disabled={busy}>
            Exclude Manually
          </button>
        </div>
      </div>

      {error && <p className="msg-err">{error}</p>}
    </div>
  );
}
