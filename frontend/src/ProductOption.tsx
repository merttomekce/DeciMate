import { CandidateEvidence } from "./CandidateDetails";
import { evidenceValue, type Candidate, type ProductAction, type Research } from "./research";

export interface ProductActions {
  busy: boolean;
  onChoose: (id: string | null) => void;
  onProductAction: (id: string, action: ProductAction) => void;
}

export function ProductOption({ item, research, busy, onChoose, onProductAction }: ProductActions & {
  item: Candidate;
  research: Research;
}) {
  const selected = item.id === research.selection;
  const canChoose = item.status === "active" || item.status === "shortlisted";
  const price = item.evidence.find((fact) => fact.field === "price_try");
  const screen = item.evidence.find((fact) => fact.field === "screen_inches");
  const status = item.dismissed ? "Dismissed" : {
    active: "Matches your brief", pending: "Needs verification", eliminated: "Outside your brief", shortlisted: "Matches your brief",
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
      <details>
        <summary>Price, specs and sources</summary>
        <CandidateEvidence candidate={item} researchId={research.id} />
      </details>
      <div className="actions">
        {item.dismissed ? <button disabled={busy} onClick={() => onProductAction(item.id, "undo")}>Restore product</button> : <>
          {item.on_shortlist ? (
            <button disabled={busy} onClick={() => onProductAction(item.id, "undo")}>Remove from shortlist</button>
          ) : item.status !== "eliminated" && (
            <button disabled={busy} onClick={() => onProductAction(item.id, "shortlist")}>Add to shortlist</button>
          )}
          {canChoose && <button disabled={busy} onClick={() => onChoose(selected ? null : item.id)}>
            {selected ? "Clear my choice" : "Choose this product"}
          </button>}
          {item.status !== "eliminated" && <button className="text-button product-dismiss" disabled={busy}
            onClick={() => onProductAction(item.id, "eliminate")}>Dismiss</button>}
        </>}
      </div>
    </article>
  );
}
