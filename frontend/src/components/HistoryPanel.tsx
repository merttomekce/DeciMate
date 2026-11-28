import { useState } from "react";
import { api, ApiError } from "../api/client";
import type { Candidate, DecisionEvent } from "../api/types";

interface Props {
  sessionId: string;
  history: DecisionEvent[];
  candidates: Candidate[];
  onUpdated: () => void;
}

export function HistoryPanel({ sessionId, history, candidates, onUpdated }: Props) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const nameOf = (cid: string) => candidates.find((c) => c.id === cid)?.name ?? cid;

  async function reverse(eventId: string) {
    setBusy(true);
    setError(null);
    try {
      await api.reverseDecision(sessionId, eventId, "Reversed from history");
      onUpdated();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not reverse decision");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card stack gap-sm">
      <h2>Decision History ({history.length} events)</h2>
      {history.length === 0 ? (
        <p className="muted">No decision events recorded yet.</p>
      ) : (
        <table className="table">
          <thead>
            <tr>
              <th>#</th>
              <th>Candidate</th>
              <th>Event</th>
              <th>Transition</th>
              <th>Reason</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>
            {history.map((e) => (
              <tr key={e.id} className={e.reversed ? "muted" : ""}>
                <td>{e.seq}</td>
                <td>{nameOf(e.candidate_id)}</td>
                <td>
                  <code>{e.kind}</code> ({e.actor}) {e.reversed ? "[reversed]" : ""}
                </td>
                <td>
                  {e.from_state ?? "—"} &rarr; <strong>{e.to_state}</strong>
                </td>
                <td>{e.reason}</td>
                <td>
                  {!e.reversed && e.kind !== "candidate_added" && e.kind !== "recheck" && (
                    <button type="button" className="btn-xs btn-secondary" onClick={() => reverse(e.id)} disabled={busy}>
                      Reverse
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {error && <p className="msg-err">{error}</p>}
    </section>
  );
}
