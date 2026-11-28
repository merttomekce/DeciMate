import { useState } from "react";

import { evidenceLink, type Candidate, type Evidence } from "./research";

function valueOf(item: Evidence) {
  if (item.value === null || item.verification !== "verified") return item.verification;
  if (item.field === "screen_inches") return item.value + " in";
  const old = Date.now() - new Date(item.checked_at).getTime() > 86_400_000;
  return item.value.toLocaleString() + " TL" + (old ? " (historical)" : "");
}

export function CandidateDetails({
  candidate, researchId, busy, selected, onDecide, onSelect,
}: {
  candidate: Candidate;
  researchId: string;
  busy: boolean;
  selected: boolean;
  onDecide: (action: "eliminate" | "shortlist" | "undo", reason?: string) => void;
  onSelect: () => void;
}) {
  const [reason, setReason] = useState("");
  const eligible = candidate.status === "active" || candidate.status === "shortlisted";
  return (
    <section className="details" aria-label="Candidate details">
      <h3>{candidate.name}</h3>
      <p><strong className={"state " + candidate.status}>{candidate.status}</strong> {candidate.reason}</p>
      <p>{candidate.note}</p>
      <ul className="evidence">
        {candidate.evidence.map((item) => (
          <li key={item.id}>
            <strong>{item.field === "price_try" ? "Price" : "Screen"}</strong> {valueOf(item)}
            <small>
              <a href={item.source_url ?? evidenceLink(researchId, item.id)} target="_blank" rel="noreferrer">
                {item.source_label}
              </a>
              {" · "}{new Date(item.checked_at).toLocaleString()}
            </small>
          </li>
        ))}
      </ul>
      <div className="actions">
        {candidate.status === "active" && <button disabled={busy} onClick={() => onDecide("shortlist")}>Shortlist</button>}
        {candidate.can_undo && <button disabled={busy} onClick={() => onDecide("undo")}>Undo last decision</button>}
        {eligible && <button disabled={busy} onClick={onSelect}>{selected ? "Clear final choice" : "Choose as final"}</button>}
      </div>
      {candidate.status !== "eliminated" && (
        <form className="eliminate" onSubmit={(event) => {
          event.preventDefault();
          if (reason.trim()) onDecide("eliminate", reason.trim());
        }}>
          <label>
            Elimination reason
            <input value={reason} onChange={(event) => setReason(event.target.value)} maxLength={240} required />
          </label>
          <button disabled={busy || !reason.trim()}>Eliminate</button>
        </form>
      )}
    </section>
  );
}
