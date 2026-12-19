import { demo } from "./demo";
import { useState } from "react";

import { evidenceLink, evidenceValue, type Candidate } from "./research";

export function CandidateEvidence({ candidate, researchId }: { candidate: Pick<Candidate, "evidence" | "attributes">; researchId: string }) {
  return (
    <ul className="evidence">
      {candidate.evidence.map((item) => (
        <li key={item.id}>
          <div className="evidence-value">
            <strong>{item.field === "price_try" ? "Price" : "Screen size"}</strong>
            <span>{evidenceValue(item)}</span>
          </div>
          <small>
            {demo ? item.source_label : <a href={item.source_url ?? evidenceLink(researchId, item.id)} target="_blank" rel="noreferrer">
              {item.source_label}
            </a>}
            {" · "}<time dateTime={item.checked_at}>{new Date(item.checked_at).toLocaleString()}</time>
          </small>
          {item.quote && <p className="muted">“{item.quote}”</p>}
        </li>
      ))}
      {candidate.attributes.map((item) => <li key={item.id}>
        <div className="evidence-value">
          <strong>{item.name.replaceAll("_", " ")}</strong>
          <span>{item.value}{item.verification !== "verified" && ` · ${item.verification}`}</span>
        </div>
        <small>{demo ? item.source_label : <a href={item.source_url ?? evidenceLink(researchId, item.id)} target="_blank" rel="noreferrer">{item.source_label}</a>}</small>
        {item.quote && <p className="muted">“{item.quote}”</p>}
      </li>)}
    </ul>
  );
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
      <div className="details-heading">
        <h3>{candidate.name}</h3>
        <span className={"state " + candidate.status}>{candidate.status}</span>
      </div>
      {candidate.model_code && <p className="muted">{candidate.model_code}</p>}
      <p>{candidate.reason}</p>
      {candidate.note && <p className="muted">{candidate.note}</p>}
      <CandidateEvidence candidate={candidate} researchId={researchId} />
      <div className="actions">
        {candidate.status === "active" && <button disabled={busy} onClick={() => onDecide("shortlist")}>Shortlist</button>}
        {candidate.can_undo && <button disabled={busy} onClick={() => onDecide("undo")}>Undo last decision</button>}
        {eligible && <button className={selected ? "" : "primary"} disabled={busy} onClick={onSelect}>{selected ? "Clear final choice" : "Choose as final"}</button>}
      </div>
      {candidate.status !== "eliminated" && (
        <details className="eliminate-disclosure">
          <summary className="disclosure-action">Eliminate candidate</summary>
          <form className="eliminate" onSubmit={(event) => {
            event.preventDefault();
            if (reason.trim()) onDecide("eliminate", reason.trim());
          }}>
            <label>
              Elimination reason
              <input value={reason} onChange={(event) => setReason(event.target.value)} maxLength={240} required disabled={busy} />
            </label>
            <button disabled={busy || !reason.trim()}>Eliminate</button>
          </form>
        </details>
      )}
    </section>
  );
}
