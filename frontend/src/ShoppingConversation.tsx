import { useState } from "react";

import { CandidateEvidence } from "./CandidateDetails";
import { BriefEditor } from "./ResearchForms";
import { CandidateComparison } from "./ResearchViews";
import { WorkspaceIcon } from "./WorkspaceIcon";
import { categoryLabel, evidenceValue, type Brief, type Candidate, type Research } from "./research";

export function ShoppingConversation({ research, busy, progress, onReply, onConfirm, onRun, onChoose, onShortlist }: {
  research: Research;
  busy: boolean;
  progress: string | null;
  onReply: (message: string | null) => Promise<boolean>;
  onConfirm: (brief: Brief) => void;
  onRun: () => void;
  onChoose: (id: string | null) => void;
  onShortlist: (id: string) => void;
}) {
  const [answer, setAnswer] = useState("");
  const [compareIds, setCompareIds] = useState<string[]>([]);
  const brief = research.brief;
  const selected = research.candidates.find((item) => item.id === research.selection);
  const products = research.candidates.filter((item) => item.status !== "eliminated");
  const excluded = research.candidates.filter((item) => item.status === "eliminated");
  const offer = (item: Candidate) => (
    <article className="shopping-product" key={item.id} id={"product-" + item.id} tabIndex={-1}>
      <div className="section-head">
        <h3>{item.name}</h3>
        <span className={"state " + item.status}>
          {{ active: "Matches your brief", pending: "Needs verification", eliminated: "Outside your brief", shortlisted: "Shortlisted" }[item.status]}
        </span>
      </div>
      <p>{evidenceValue(item.evidence.find((fact) => fact.field === "price_try"))}</p>
      <p className="muted">{item.reason}</p>
      <details>
        <summary>Price, specs and sources</summary>
        <CandidateEvidence candidate={item} researchId={research.id} />
      </details>
      {(item.status === "active" || item.status === "shortlisted") && (
        <div className="actions">
          {item.status === "active" && <button disabled={busy} onClick={() => onShortlist(item.id)}>Shortlist</button>}
          <button disabled={busy} onClick={() => onChoose(item.id === research.selection ? null : item.id)}>
            {item.id === research.selection ? "Clear my choice" : "Choose this product"}
          </button>
        </div>
      )}
    </article>
  );

  async function reply(message: string | null) {
    if (await onReply(message)) setAnswer("");
  }

  return (
    <section className="shopping-chat" aria-label="Research conversation">
      <ol className="chat-transcript" aria-label="Conversation">
        <li className="chat-message chat-user"><strong>You</strong><p>{research.request}</p></li>
        {research.needs_turns.map((turn, index) => (
          <li className="chat-turn" key={index}>
            <div className="chat-message chat-assistant"><strong>DeciMate</strong><p>{turn.question}</p></div>
            <div className="chat-message chat-user"><strong>You</strong><p>{turn.answer ?? "Skipped"}</p></div>
          </li>
        ))}
        {research.follow_up && !research.confirmed && (
          <li className="chat-message chat-assistant" key={research.needs_turns.length}>
            <strong>DeciMate</strong><p id="needs-question">{research.follow_up}</p>
          </li>
        )}
      </ol>

      {research.follow_up && !research.confirmed && (
        <form className="panel reply-box" onSubmit={(event) => {
          event.preventDefault();
          if (answer.trim()) void reply(answer);
        }}>
          <label htmlFor="needs-reply">Your reply</label>
          <textarea id="needs-reply" aria-describedby="needs-question" value={answer}
            rows={2} maxLength={2000} disabled={busy} onChange={(event) => setAnswer(event.target.value)} />
          <div className="actions">
            <button type="submit" className="primary" disabled={busy || !answer.trim()}>Send reply <WorkspaceIcon name="arrowUp" /></button>
            <button type="button" disabled={busy} onClick={() => void reply(null)}>Skip question</button>
          </div>
        </form>
      )}

      <section className="panel shopping-brief" aria-labelledby="shopping-brief-heading">
        <div className="section-head">
          <h2 id="shopping-brief-heading">What we’ll look for</h2>
          {research.confirmed && <span className="status-label">Confirmed</span>}
        </div>
        <dl className="shopping-needs">
          <div><dt>Product</dt><dd>{brief.category === "other" ? "Not specified" : categoryLabel(brief.category)}</dd></div>
          <div><dt>Budget limit</dt><dd>{brief.budget_try === null ? "No limit set" : brief.budget_try.toLocaleString() + " TL"}</dd></div>
          {brief.min_screen_inches !== null && <div><dt>Minimum screen size</dt><dd>{brief.min_screen_inches} in</dd></div>}
          {!!brief.preferences.length && <div><dt>Preferences</dt><dd>{brief.preferences.join(", ")}</dd></div>}
        </dl>
        <div className="actions">
          {!research.confirmed && <button className="primary" disabled={busy} onClick={() => onConfirm(brief)}>Confirm and find products</button>}
          {research.confirmed && !research.researched && <button className="primary" disabled={busy} onClick={onRun}>Find products</button>}
        </div>
        <details className="shopping-edit" key={JSON.stringify(brief)}>
          <summary>Edit brief</summary>
          <BriefEditor brief={brief} busy={busy} categoryLocked={research.researched || research.candidates.length > 0} onSave={onConfirm} />
        </details>
        {progress && <p role="status" className="muted shopping-progress">{progress}</p>}
      </section>

      {(research.researched || research.candidates.length > 0) && (
        <section className="shopping-results" aria-labelledby="shopping-results-heading">
          <div className="section-head">
            <h2 id="shopping-results-heading">Products to consider</h2>
            {research.mode === "demo" && <span className="workspace-label">Demo results</span>}
          </div>
          {selected && <p className="notice">Your choice: <strong>{selected.name}</strong></p>}
          {!products.length && <p className="empty">No available match yet. You can review or edit your brief above.</p>}
          <div className="shopping-products">{products.map(offer)}</div>
          {products.length > 1 && <details className="panel shopping-compare">
            <summary>Compare products</summary>
            <CandidateComparison candidates={products} selectedIds={compareIds}
              onToggle={(id) => setCompareIds((ids) => ids.includes(id) ? ids.filter((item) => item !== id) : [...ids, id])}
              onOpen={(id) => document.getElementById("product-" + id)?.focus()} />
          </details>}
          {!!excluded.length && <details className="panel shopping-excluded">
            <summary>Outside your brief ({excluded.length})</summary>
            <div className="shopping-products">{excluded.map(offer)}</div>
          </details>}
        </section>
      )}
    </section>
  );
}
