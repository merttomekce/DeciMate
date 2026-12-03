import { CandidateEvidence } from "./CandidateDetails";
import { evidenceValue, type Candidate, type ProductAction, type Research } from "./research";

export interface ProductActions {
  busy: boolean;
  onChoose: (id: string | null) => void;
  onProductAction: (id: string, action: ProductAction) => void;
}

export function ProductOption({ item, research, surface = "results", busy, onChoose, onProductAction }: ProductActions & {
  item: Candidate;
  research: Research;
  surface?: "results" | "shortlist";
}) {
  const selected = item.id === research.selection;
  const canChoose = item.status === "active" || item.status === "shortlisted";
  const price = item.evidence.find((fact) => fact.field === "price_try");
  const screen = item.evidence.find((fact) => fact.field === "screen_inches");
  const status = item.dismissed ? "Hidden by you" : {
    active: "Matches your request", pending: "Needs verification", eliminated: "Outside your request", shortlisted: "Matches your request",
  }[item.status];
  const reason = item.status === "active" || item.status === "shortlisted" ? item.note : item.reason;
  return (
    <article className="shopping-product" id={"product-" + item.id} tabIndex={-1} aria-label={item.name}>
      <div className="section-head">
        <h3>{item.name}</h3>
        <span className={"state " + item.status}>{selected ? "Your choice" : status}</span>
      </div>
      <p className="product-specs">
        <strong>{price?.value != null ? evidenceValue(price) : "Price unavailable"}</strong>
        {screen?.value != null && <span>{evidenceValue(screen)}</span>}
      </p>
      {reason && <p className="muted">{reason}</p>}
      {item.preference_matches.length > 0 && <p className="product-preferences">Matches preferences · {item.preference_matches.join(" · ")}</p>}
      <details>
        <summary>Price, specs and sources</summary>
        <CandidateEvidence candidate={item} researchId={research.id} />
      </details>
      <div className="actions">
        {item.dismissed ? <button disabled={busy} onClick={() => onProductAction(item.id, "undo")}>Restore to results</button> : <>
          {item.on_shortlist ? (
            <button disabled={busy} onClick={() => onProductAction(item.id, "undo")}>Remove from shortlist</button>
          ) : item.status !== "eliminated" && (
            <button disabled={busy} onClick={() => onProductAction(item.id, "shortlist")}>Add to shortlist</button>
          )}
          {canChoose && <button disabled={busy} onClick={() => onChoose(selected ? null : item.id)}>
            {selected ? "Clear my choice" : "Choose this product"}
          </button>}
          {surface === "results" && item.status !== "eliminated" && <button className="text-button product-dismiss" disabled={busy}
            onClick={() => onProductAction(item.id, "eliminate")}>Hide from results</button>}
        </>}
      </div>
    </article>
  );
}
