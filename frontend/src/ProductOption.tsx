import { demo } from "./demo";
import { WorkspaceSelect } from "./WorkspaceSelect";
import { useState } from "react";

import { CandidateEvidence } from "./CandidateDetails";
import { evidenceValue, type Candidate, type ProductAction, type ProvideEvidencePayload, type Research } from "./research";

export interface ProductActions {
  busy: boolean;
  onChoose: (id: string | null) => void;
  onProductAction: (id: string, action: ProductAction, reason?: string) => void;
  onRecheck?: (id: string) => void;
  onProvideEvidence?: (id: string, payload: ProvideEvidencePayload) => Promise<boolean>;
}

export function ProductOption({
  item,
  research,
  surface = "results",
  busy,
  onChoose,
  onProductAction,
  onRecheck,
  onProvideEvidence,
}: ProductActions & {
  item: Candidate;
  research: Research;
  surface?: "results" | "shortlist";
}) {
  const [inspectOpen, setInspectOpen] = useState(false);
  const [evField, setEvField] = useState<"price_try" | "screen_inches" | "attribute">("attribute");
  const [evAttrName, setEvAttrName] = useState("");
  const [evValue, setEvValue] = useState("");
  const [evUrl, setEvUrl] = useState(item.listing_id ? "" : item.product_url ?? "");
  const [exclReason, setExclReason] = useState("");
  const [evError, setEvError] = useState("");

  const selected = item.id === research.selection;
  const canChoose = item.status === "active" || item.status === "shortlisted";
  const price = item.evidence.find((fact) => fact.field === "price_try");
  const screen = item.evidence.find((fact) => fact.field === "screen_inches");
  const status = item.dismissed
    ? "Excluded by you"
    : {
        active: "Shortlisted (Matches)",
        pending: "Pending Verification",
        eliminated: "Excluded",
        shortlisted: "Shortlisted",
      }[item.status];
  const reason = item.status === "active" || item.status === "shortlisted" ? item.note : item.reason;
  const specChips = item.attributes.filter((a) => a.key !== "seller_offer").slice(0, 5);
  const pendingEvals = (item.evaluations ?? []).filter((e) => e.outcome === "pending");
  const hardEvals = (item.evaluations ?? []).filter((e) => e.kind === "hard");
  const hardPassed = hardEvals.filter((e) => e.outcome === "pass").length;

  async function submitEvidence(event: React.FormEvent) {
    event.preventDefault();
    if (!onProvideEvidence || !evValue.trim() || !evUrl.trim()) return;
    setEvError("");
    const ok = await onProvideEvidence(item.id, {
      field: evField,
      attribute_name: evField === "attribute" ? evAttrName.trim() : undefined,
      value: evValue.trim(),
      source_url: evUrl.trim(),
      source_checked: true,
    });
    if (ok) {
      setEvValue("");
      setInspectOpen(false);
    } else {
      setEvError("Check the URL (http/https) and value, then try again.");
    }
  }

  return (
    <article className="shopping-product" data-saved={item.on_shortlist} data-chosen={selected} id={"product-" + item.id} tabIndex={-1} aria-label={item.name}>
      <div className="product-header-row">
        {item.image_url && (
          <img src={item.image_url} alt={item.name} className="product-thumb" loading="lazy" />
        )}
        <div className="product-header-copy">
          <div className="section-head">
            <div>
              <h3>{item.name}</h3>
              {(item.brand || item.model_code) && (
                <small className="muted">{[item.brand, item.model_code].filter(Boolean).join(" · ")}</small>
              )}
            </div>
            <span className={"state " + item.status}>{selected ? "Your choice" : status}</span>
          </div>
          <p className="product-specs">
            <strong>{price?.value != null ? evidenceValue(price) : "Price unavailable"}</strong>
            {item.listing_id ? item.product_url ?
              <a href={item.product_url + "&research=" + research.id}>Second-hand listing</a> : <span>Withdrawn</span>
              : item.seller && <span className="muted">Seller: {item.seller}</span>}
            {screen?.value != null && <span>{evidenceValue(screen)}</span>}
            {hardEvals.length > 0 && (
              <span className="muted">
                {hardPassed}/{hardEvals.length} mandatory checks matched
              </span>
            )}
          </p>
        </div>
      </div>

      {item.listing_id && !item.withdrawn && <small>Condition and specifications are reported by the seller.</small>}
      {specChips.length > 0 && (
        <ul className="spec-chip-list">
          {specChips.map((sp) => (
            <li key={sp.id} className={sp.verification === "conflicting" ? "spec-chip-conflict" : undefined}>
              {sp.name}: {sp.value}
              {sp.verification === "inferred" ? " (inferred)" : sp.verification === "conflicting" ? " (conflicting)" : ""}
            </li>
          ))}
        </ul>
      )}

      {reason && <p className="muted">{reason}</p>}
      {item.preference_matches.length > 0 && (
        <p className="product-preferences">Matches preferences · {item.preference_matches.join(" · ")}</p>
      )}

      {!item.listing_id && item.source_urls && item.source_urls.length > 0 && (
        <p className="product-sources-inline">
          Sources:{" "}
          {item.source_urls.slice(0, 3).map((url, idx) => {
            let label = "Source";
            try {
              label = new URL(url).hostname.replace(/^www\./, "");
            } catch {
              label = "Source";
            }
            return (
              <span key={url}>
                {idx > 0 ? " · " : ""}
                <a href={url} target="_blank" rel="noreferrer">
                  {label}
                </a>
              </span>
            );
          })}
        </p>
      )}

      <details>
        <summary className="disclosure-action">Price, specs and sources</summary>
        <CandidateEvidence candidate={item} researchId={research.id} />
      </details>

      {!demo && item.status === "pending" && (
        <details open={inspectOpen} onToggle={(e) => setInspectOpen(e.currentTarget.open)}>
          <summary className="disclosure-action">Resolve or inspect pending evidence</summary>
          <div className="pending-inspector">
            <p><strong>Reason:</strong> {item.reason}</p>
            {pendingEvals.length > 0 && (
              <ul>
                {pendingEvals.map((ev) => (
                  <li key={ev.requirement}>
                    <strong>{ev.requirement}:</strong> {ev.missing_information || ev.explanation}
                    {ev.source_urls.length > 0 && (
                      <>
                        {" "}
                        (
                        {ev.source_urls.map((u, i) => (
                          <a key={u} href={u} target="_blank" rel="noreferrer">
                            {i > 0 ? ", " : ""}source
                          </a>
                        ))}
                        )
                      </>
                    )}
                  </li>
                ))}
              </ul>
            )}
            <div className="actions">
              {onRecheck && !item.listing_id && (
                <button type="button" disabled={busy} onClick={() => onRecheck(item.id)}>
                  Request additional research
                </button>
              )}
              <button type="button" disabled={busy} onClick={() => setInspectOpen(false)}>
                Keep Pending
              </button>
            </div>
            {onProvideEvidence && (
              <form className="pending-evidence-form" onSubmit={submitEvidence}>
                <p><strong>Provide missing specification or source</strong></p>
                <div className="pending-evidence-grid">
                  <label>
                    Type
                    <WorkspaceSelect value={evField} onValueChange={(value) => setEvField(value as typeof evField)}>
                      <option value="attribute">Specification attribute</option>
                      <option value="price_try">Price (TL)</option>
                      <option value="screen_inches">Screen size (in)</option>
                    </WorkspaceSelect>
                  </label>
                  {evField === "attribute" && (
                    <label>
                      Attribute name
                      <input value={evAttrName} onChange={(e) => setEvAttrName(e.target.value)} placeholder="e.g. HDMI 2.1, RAM" required />
                    </label>
                  )}
                  <label>
                    Value
                    <input value={evValue} onChange={(e) => setEvValue(e.target.value)} placeholder="e.g. Yes, 16 GB, 28500" required />
                  </label>
                  <label>
                    Source URL
                    <input type="url" value={evUrl} onChange={(e) => setEvUrl(e.target.value)} placeholder="https://..." required />
                  </label>
                </div>
                {evError && <p className="error" role="alert">{evError}</p>}
                <button type="submit" disabled={busy}>Save and re-evaluate</button>
              </form>
            )}
            <div className="pending-exclude-row">
              <input
                value={exclReason}
                onChange={(e) => setExclReason(e.target.value)}
                placeholder="Optional reason for exclusion"
                maxLength={200}
              />
              <button
                type="button"
                disabled={busy}
                onClick={() => onProductAction(item.id, "eliminate", exclReason.trim() || "Excluded by user from pending.")}
              >
                Exclude product
              </button>
            </div>
          </div>
        </details>
      )}

      <div className="actions">
        {item.dismissed ? (
          <button disabled={busy} onClick={() => onProductAction(item.id, "undo")}>Restore to results</button>
        ) : (
          <>
            {item.on_shortlist ? (
              <button disabled={busy} onClick={() => onProductAction(item.id, "undo")}>Remove from shortlist</button>
            ) : (
              item.status !== "eliminated" && (
                <button disabled={busy} onClick={() => onProductAction(item.id, "shortlist")}>Add to shortlist</button>
              )
            )}
            {canChoose && (
              <button disabled={busy} onClick={() => onChoose(selected ? null : item.id)}>
                {selected ? "Clear my choice" : "Choose this product"}
              </button>
            )}
            {surface === "results" && item.status !== "eliminated" && (
              <button
                className="subtle-action product-dismiss"
                disabled={busy}
                onClick={() => onProductAction(item.id, "eliminate", "Excluded by user.")}
              >
                Exclude
              </button>
            )}
          </>
        )}
      </div>
    </article>
  );
}
