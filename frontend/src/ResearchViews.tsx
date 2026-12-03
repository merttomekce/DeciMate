import { useState } from "react";

import { ComparisonReviews } from "./ComparisonReviews";
import { CandidateEvidence } from "./CandidateDetails";
import { evidenceValue, type Candidate, type Research } from "./research";

export function CandidateComparison({ researchId, candidates, selectedIds, onToggle, onOpen }: {
  researchId: string;
  candidates: Candidate[];
  selectedIds: string[];
  onToggle: (id: string) => void;
  onOpen: (id: string) => void;
}) {
  const selected = candidates.filter((item) => selectedIds.includes(item.id));
  return (
    <section className="panel">
      <div className="section-head"><h2>Compare candidates</h2><small>{selected.length} of 3 selected</small></div>
      <p className="muted">Choose up to three. Unknown or historical prices are marked in the table.</p>
      <fieldset className="compare-picks" aria-label="Candidates to compare">
        {candidates.map((item) => {
          const checked = selectedIds.includes(item.id);
          return <label className="check" key={item.id}>
            <input type="checkbox" checked={checked} disabled={!checked && selectedIds.length >= 3}
              onChange={() => onToggle(item.id)} />{item.name}
          </label>;
        })}
      </fieldset>
      {selected.length ? (
        <div className="table-scroll" tabIndex={0} aria-label="Candidate comparison table">
          <table>
            <thead><tr><th scope="col">Evidence</th>{selected.map((item) =>
              <th scope="col" key={item.id}><button className="text-button" onClick={() => onOpen(item.id)}>{item.name}</button></th>,
            )}</tr></thead>
            <tbody>
              <tr><th scope="row">Status</th>{selected.map((item) => <td key={item.id}><span className={"state " + item.status}>{item.status}</span></td>)}</tr>
              <tr><th scope="row">Price</th>{selected.map((item) => <td key={item.id}>{evidenceValue(item.evidence.find((value) => value.field === "price_try"))}</td>)}</tr>
              <tr><th scope="row">Screen</th>{selected.map((item) => <td key={item.id}>{evidenceValue(item.evidence.find((value) => value.field === "screen_inches"))}</td>)}</tr>
              <tr><th scope="row">Reason</th>{selected.map((item) => <td key={item.id}>{item.reason}</td>)}</tr>
              <tr><th scope="row">Trade-offs</th>{selected.map((item) => <td key={item.id}>{item.note || "None recorded"}</td>)}</tr>
              <tr><th scope="row">User reviews</th>{selected.map(item => <td key={item.id}>
                {item.model_code ? <ComparisonReviews key={JSON.stringify([researchId, item.model_code])}
                  researchId={researchId} model={item.model_code} /> : <small>Exact model code unavailable.</small>}
              </td>)}</tr>
            </tbody>
          </table>
        </div>
      ) : <p className="empty">Select candidates to compare their evidence side by side.</p>}
    </section>
  );
}

export function DecisionSummary({ research, busy, onChoose, onOpen }: {
  research: Research;
  busy: boolean;
  onChoose: (id: string | null) => void;
  onOpen: (id: string) => void;
}) {
  const final = research.candidates.find((item) => item.id === research.selection);
  const shortlist = research.candidates.filter((item) => item.status === "shortlisted");
  const alternatives = research.candidates.filter((item) => ["pending", "eliminated"].includes(item.status));
  const eligible = research.candidates.filter((item) => ["active", "shortlisted"].includes(item.status));
  return (
    <section className="panel final-panel">
      <div className="section-head">
        <h2>Decision summary</h2>
        {final && <button disabled={busy} onClick={() => onChoose(null)}>Clear final choice</button>}
      </div>
      {final ? (
        <div className="final-choice">
          <h3>{final.name}</h3><p>{final.reason}</p>
          {final.note && <p className="muted">{final.note}</p>}
          <CandidateEvidence candidate={final} researchId={research.id} />
        </div>
      ) : eligible.length ? (
        <form className="actions" onSubmit={(event) => {
          event.preventDefault();
          const id = String(new FormData(event.currentTarget).get("candidate") ?? "");
          if (id) onChoose(id);
        }}>
          <label>Final candidate
            <select name="candidate" defaultValue="" required disabled={busy}>
              <option value="" disabled>Choose a candidate</option>
              {eligible.map((item) => <option value={item.id} key={item.id}>{item.name}</option>)}
            </select>
          </label>
          <button className="primary" disabled={busy}>Save final choice</button>
        </form>
      ) : <p className="empty">No candidate currently meets the hard constraints. Review the brief or add evidence.</p>}
      {shortlist.length > 0 && <div className="summary-group">
        <h3>Shortlist</h3><ul>{shortlist.map((item) => <li key={item.id}>
          <button className="text-button" onClick={() => onOpen(item.id)}>{item.name}</button>
        </li>)}</ul>
      </div>}
      {alternatives.length > 0 && <div className="summary-group">
        <h3>Unresolved and eliminated candidates</h3>
        <ul>{alternatives.map((item) => <li key={item.id}>
          <button className="text-button" onClick={() => onOpen(item.id)}>{item.name}</button>
          <span className={"state " + item.status}>{item.status}</span>
          <p>{item.reason}</p>
        </li>)}</ul>
      </div>}
    </section>
  );
}

export function ResearchHistory({ research }: { research: Research }) {
  const [filter, setFilter] = useState("");
  const events = research.history.filter((event) => !filter || event.candidate_id === filter).reverse();
  return (
    <section className="panel">
      <div className="section-head">
        <h2>Decision history</h2>
        <label>Filter by candidate
          <select value={filter} onChange={(event) => setFilter(event.target.value)}>
            <option value="">All events</option>
            {research.candidates.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
          </select>
        </label>
      </div>
      {!events.length ? <p className="empty">No events for this selection yet.</p> : (
        <ol className="history">
          {events.map((event) => (
            <li key={event.id}>
              <div><strong>{research.candidates.find((item) => item.id === event.candidate_id)?.name ?? "Research"}</strong>
                <time dateTime={event.at}>{new Date(event.at).toLocaleString()}</time></div>
              <p>{event.reason}</p>
              {event.brief && <small>
                {event.brief.budget_try === null ? "Any budget" : event.brief.budget_try.toLocaleString() + " TL budget"}
                {" · "}{event.brief.min_screen_inches === null ? "Any screen size" : event.brief.min_screen_inches + " in minimum"}
              </small>}
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
