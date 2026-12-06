import { WorkspaceSelect } from "./WorkspaceSelect";
import { useState } from "react";

import { ProductOption, type ProductActions } from "./ProductOption";
import { CandidateComparison, MAX_COMPARISON_PRODUCTS } from "./ResearchViews";
import { categoryLabel, type Research, type ResearchSummary } from "./research";

export function ShortlistPage({
  research,
  sessions,
  chatUrl,
  compareUrl,
  onOpen,
  ...actions
}: ProductActions & {
  research: Research | null;
  sessions: ResearchSummary[];
  chatUrl: string;
  compareUrl: string;
  onOpen: (id: string) => void;
}) {
  return (
    <section className="shortlist-page" aria-labelledby="shortlist-title">
      <header className="shortlist-heading">
        <div>
          <h1 id="shortlist-title">Shortlist</h1>
          <p className="muted">Viable and saved products from your research session.</p>
        </div>
        <div className="actions">
          <a className="action-link" href={compareUrl}>Compare products</a>
          <a className="action-link" href={chatUrl}>{research ? "Back to chat" : "Open research chat"}</a>
        </div>
      </header>
      {sessions.length > 0 && (
        <label className="shortlist-session">
          Research conversation
          <WorkspaceSelect value={research?.id ?? ""} onValueChange={(value) => onOpen(value)} disabled={actions.busy}>
            {!research && <option value="" disabled>Choose a conversation</option>}
            {sessions.map((item) => (
              <option key={item.id} value={item.id}>
                {categoryLabel(item.category)} · {item.shortlisted} saved · {item.request.slice(0, 72)}
              </option>
            ))}
          </WorkspaceSelect>
        </label>
      )}
      {research ? (
        <SavedOptions key={research.id} research={research} chatUrl={chatUrl} compareUrl={compareUrl} {...actions} />
      ) : (
        <p className="empty">Start or select a research session to view shortlisted products.</p>
      )}
    </section>
  );
}

function SavedOptions({
  research,
  chatUrl,
  compareUrl,
  ...actions
}: ProductActions & { research: Research; chatUrl: string; compareUrl: string }) {
  const [comparison, setComparison] = useState<string[] | null>(null);
  const explicitSaved = research.candidates.filter((item) => item.on_shortlist && item.status !== "eliminated");
  const viable = research.candidates.filter((item) => item.status === "active" || item.status === "shortlisted");
  const saved = explicitSaved.length > 0 ? explicitSaved : viable;
  const previous = research.candidates.find((item) => item.id === research.selection);
  const selected =
    comparison === null
      ? saved.slice(0, MAX_COMPARISON_PRODUCTS).map((item) => item.id)
      : comparison.filter((id) => saved.some((item) => item.id === id));

  function toggle(id: string) {
    setComparison(selected.includes(id) ? selected.filter((item) => item !== id) : [...selected, id].slice(0, MAX_COMPARISON_PRODUCTS));
  }

  return (
    <>
      {previous && <p className="notice">Your choice <strong>{previous.name}</strong></p>}
      {!saved.length && (
        <div className="panel">
          <h2>No shortlisted products yet</h2>
          <p className="muted">Viable products meeting hard constraints or products you save in chat appear here.</p>
          <a className="action-link" href={chatUrl}>Open conversation</a>
        </div>
      )}
      {saved.length > 0 && (
        <div className="shortlist-options">
          {saved.map((item) => (
            <ProductOption key={item.id} item={item} research={research} surface="shortlist" {...actions} />
          ))}
        </div>
      )}
      {saved.length > 0 && (
        <p className="muted">
          Removing a product updates both your Shortlist and <a href={compareUrl}>Feature Comparison</a>.
        </p>
      )}
      {saved.length === 1 && <p className="muted">Add or discover another option to compare side by side.</p>}
      {saved.length > 1 && (
        <CandidateComparison
          candidates={saved}
          selectedIds={selected}
          onToggle={toggle}
          onOpen={(id) => document.getElementById("product-" + id)?.focus()}
        />
      )}
    </>
  );
}
