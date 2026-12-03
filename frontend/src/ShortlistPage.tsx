import { CandidateComparison } from "./ResearchViews";
import { ProductOption, type ProductActions } from "./ProductOption";
import { categoryLabel, type Research, type ResearchSummary } from "./research";
import { useState } from "react";

export function ShortlistPage({ research, sessions, chatUrl, onOpen, ...actions }: ProductActions & {
  research: Research | null;
  sessions: ResearchSummary[];
  chatUrl: string;
  onOpen: (id: string) => void;
}) {
  return (
    <section className="shortlist-page" aria-labelledby="shortlist-title">
      <header className="shortlist-heading">
        <div><h1 id="shortlist-title">Shortlist</h1>
          <p className="muted">Keep the products you’re considering together and compare them before you choose.</p>
        </div>
        <a href={chatUrl}>{research ? "Back to chat" : "Open research chat"}</a>
      </header>
      {sessions.length > 0 && <label className="shortlist-session">Research conversation
        <select value={research?.id ?? ""} onChange={(event) => onOpen(event.target.value)} disabled={actions.busy}>
          {!research && <option value="" disabled>Choose a conversation</option>}
          {sessions.map((item) => <option key={item.id} value={item.id}>
            {categoryLabel(item.category)} · {item.shortlisted} saved · {item.request.slice(0, 72)}
          </option>)}
        </select>
      </label>}
      {research ? <SavedOptions key={research.id} research={research} chatUrl={chatUrl} {...actions} /> : (
        <p className="empty">Add a product to your shortlist from a research chat to see it here.</p>
      )}
    </section>
  );
}

function SavedOptions({ research, chatUrl, ...actions }: ProductActions & { research: Research; chatUrl: string }) {
  const [comparison, setComparison] = useState<string[] | null>(null);
  const saved = research.candidates.filter((item) => item.on_shortlist);
  const dismissed = research.candidates.filter((item) => item.dismissed);
  const previous = research.candidates.find((item) => item.id === research.selection);
  const selected = comparison === null ? saved.slice(0, 3).map((item) => item.id) :
    comparison.filter((id) => saved.some((item) => item.id === id));
  function toggle(id: string) {
    setComparison(selected.includes(id) ? selected.filter((item) => item !== id) : [...selected, id].slice(0, 3));
  }
  return (
    <>
      {previous && <p className="notice">Your choice <strong>{previous.name}</strong></p>}
      {!saved.length && <div className="panel">
        <h2>No saved products yet</h2>
        <p className="muted">Use Add to shortlist on a product in the conversation.</p>
        <a href={chatUrl}>See the conversation</a>
      </div>}
      {saved.length > 0 && <div className="shortlist-options">
        {saved.map((item) => <ProductOption key={item.id} item={item} research={research} {...actions} />)}
      </div>}
      {saved.length === 1 && <p className="muted">Save another option to compare them side by side.</p>}
      {saved.length > 1 && <CandidateComparison candidates={saved} selectedIds={selected} onToggle={toggle}
        onOpen={(id) => document.getElementById("product-" + id)?.focus()} />}
      {dismissed.length > 0 && <details className="panel shopping-excluded">
        <summary>Dismissed products ({dismissed.length})</summary>
        <div className="shortlist-options">{dismissed.map((item) => <ProductOption key={item.id}
          item={item} research={research} {...actions} />)}</div>
      </details>}
    </>
  );
}
