import { demo } from "./demo";
import { WorkspaceSelect } from "./WorkspaceSelect";
import { WorkspaceIcon } from "./WorkspaceIcon";
import { useState } from "react";

import { CandidateEvidence } from "./CandidateDetails";
import { evidenceValue, type Candidate, type ProductAction, type ProvideEvidencePayload, type RequirementEvaluation, type Research } from "./research";

function readable(text: string) {
  return text.replaceAll("_", " ").replace(/\s+/g, " ").trim();
}

function checkName(name: string) {
  const text = readable(name);
  if (/^(budget|budget try|price try|price)$/i.test(text)) return "Price";
  if (/^(screen size|screen inches|min screen inches)$/i.test(text)) return "Screen size";
  return text.replace(/^./, c => c.toUpperCase());
}

function groupChecks(checks: RequirementEvaluation[]) {
  const groups = new Map<string, RequirementEvaluation[]>();
  for (const check of checks) {
    const name = checkName(check.requirement) + (check.kind === "preference" ? " (optional)" : "");
    const group = groups.get(name) ?? [];
    group.push(check);
    groups.set(name, group);
  }
  return groups;
}

function checkExplanation(check: RequirementEvaluation) {
  const reason = readable(check.missing_information || check.explanation);
  return reason.replace(/ needs comparable, verified evidence\.$/, " hasn’t been confirmed by a source.")
    .replace(/\bat most /gi, "up to ")
    .replace(/\b(\d+) TRY\b/g, (_, price) => Number(price).toLocaleString("en-US") + " TL");
}

function sourceName(url: string) {
  try { return new URL(url).hostname.replace(/^www\./, ""); }
  catch { return "Source"; }
}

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
  const checks = item.evaluations ?? [];
  const pending = [...new Set(checks.filter(c => c.kind === "hard" && c.outcome === "pending")
    .map(c => checkName(c.requirement)))];
  const sources = [...new Set(item.source_urls)];
  const features = item.attributes.filter(a => a.key !== "seller_offer" && a.key !== "brand" && a.verification === "verified" && a.value.length < 35)
    .map(a => /^(resolution|panel technology|operating system)$/i.test(readable(a.name))
      ? a.value : `${readable(a.name)} ${a.value}`);
  const highlights = [...new Set(features)].slice(0, 3);
  const conflicts = [...new Set(item.attributes.filter(a => a.verification === "conflicting").map(a => readable(a.name)))];
  const identifiers = [item.brand, item.model_code].filter(value =>
    value && !item.name.toLowerCase().includes(value.toLowerCase()));
  const detailsId = "details-" + item.id;
  const status = item.dismissed ? "Excluded by you" : selected ? "Your choice" : {
    pending: "Needs checking", eliminated: "Not a match", active: "Matches your search", shortlisted: "Shortlisted",
  }[item.status];
  const fields = pending.map(name => name === "Price" || name === "Screen size" ? name.toLowerCase() : name);
  const reason = item.status === "pending" && pending.length
    ? `Verify ${new Intl.ListFormat("en").format(fields)} before choosing.`
    : !canChoose ? readable(item.reason) : "";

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
        {item.image_url && <img src={item.image_url} alt="" className="product-thumb" loading="lazy" />}
        <div className="product-header-copy">
          <h3>{item.name}</h3>
          <div className="product-specs">
            {identifiers.length > 0 && <span>{identifiers.join(" · ")}</span>}
            {screen && <span>{evidenceValue(screen)}</span>}
            {highlights.map(feature => <span key={feature}>{feature}</span>)}
          </div>
        </div>
        <div className="product-price">
          <strong>{price ? evidenceValue(price) : "Price unavailable"}</strong>
          {item.listing_id ? item.product_url ?
            <a href={item.product_url + "&research=" + research.id}>Second-hand listing</a> : <span>Withdrawn</span>
            : item.seller && <span>{item.seller}</span>}
        </div>
      </div>
      {item.listing_id && !item.withdrawn && <small>Condition and specifications are reported by the seller.</small>}
      <div className="product-fit">
        <strong className={"state " + item.status}>{status}</strong>
        {reason && <span>{reason}</span>}
        {conflicts.length > 0 && <span>Sources disagree on {conflicts.join(", ")}.</span>}
        {item.preference_matches.length > 0 && <span>Matches your preferences for {item.preference_matches.map(readable).join(", ")}.</span>}
      </div>
      <div className="product-tools">
        <button className="product-details-toggle" aria-expanded={inspectOpen} aria-controls={detailsId}
          onClick={() => setInspectOpen(open => !open)}>
          Details &amp; sources <WorkspaceIcon name="chevron" />
        </button>
        {item.dismissed ? (
          <button disabled={busy} onClick={() => onProductAction(item.id, "undo")}>Restore to results</button>
        ) : (
          <>
            {item.on_shortlist ? (
              <button disabled={busy} onClick={() => onProductAction(item.id, "undo")}>Remove from shortlist</button>
            ) : (
              item.status !== "eliminated" && (
                <button disabled={busy} onClick={() => onProductAction(item.id, "shortlist")}><WorkspaceIcon name="bookmark" />Add to shortlist</button>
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
      <div id={detailsId} className="product-breakdown" hidden={!inspectOpen}>
        {inspectOpen && <>
          {item.note && <p>{item.note}</p>}
          {checks.length > 0 && <section>
            <h4>How it fits</h4>
            <ul className="product-checks">
              {Array.from(groupChecks(checks), ([name, group]) => {
                const failed = group.some(check => check.outcome === "fail");
                const unknown = group.some(check => check.outcome === "pending");
                const urls = [...new Set(group.flatMap(check => check.source_urls))];
                return (
                  <li key={name}>
                    <strong>{name}</strong>
                    <span>{failed ? "Doesn’t match" : unknown ? "Needs checking" : "Matches"}</span>
                    {[...new Set(group.map(checkExplanation))].map(text => <small key={text}>{text}</small>)}
                    {urls.map(url => <a key={url} href={url} target="_blank" rel="noreferrer">{sourceName(url)}</a>)}
                  </li>
                );
              })}
            </ul>
          </section>}
          {!demo && item.status === "pending" && (
            <div className="pending-inspector">
              <div className="actions">
                {onRecheck && !item.listing_id && (
                  <button type="button" disabled={busy} onClick={() => onRecheck(item.id)}>
                    Check again
                  </button>
                )}
                <button type="button" disabled={busy} onClick={() => setInspectOpen(false)}>
                  Close details
                </button>
              </div>
              {onProvideEvidence && (
                <details>
                  <summary>Add a missing detail</summary>
                  <form className="pending-evidence-form" onSubmit={submitEvidence}>
                    <div className="pending-evidence-grid">
                      <label>
                        Type
                        <WorkspaceSelect value={evField} onValueChange={(value) => setEvField(value as typeof evField)}>
                          <option value="attribute">Feature</option>
                          <option value="price_try">Price (TL)</option>
                          <option value="screen_inches">Screen size (in)</option>
                        </WorkspaceSelect>
                      </label>
                      {evField === "attribute" && (
                        <label>
                          Feature name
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
                    <button type="submit" disabled={busy}>Save and check again</button>
                  </form>
                </details>
              )}
              <details>
                <summary>Exclude with a reason</summary>
                <div className="pending-exclude-row">
                  <input
                    value={exclReason}
                    onChange={(e) => setExclReason(e.target.value)}
                    aria-label="Reason for exclusion" placeholder="Optional reason for exclusion"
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
              </details>
            </div>
          )}

          <h4>Specifications and sources</h4>
          {!item.listing_id && sources.length > 0 && <div className="product-sources-inline">
            {sources.map((url, i) => <a key={url} href={url} target="_blank" rel="noreferrer">{sourceName(url)} ({i + 1})</a>)}
          </div>}
          <CandidateEvidence candidate={item} researchId={research.id} />
        </>}
      </div>
    </article>
  );
}
