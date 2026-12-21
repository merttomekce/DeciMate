import { demo } from "./demo";
import { WorkspaceSelect } from "./WorkspaceSelect";
import { WorkspaceIcon } from "./WorkspaceIcon";
import { useState } from "react";

import { evidenceValue, type AttributeEvidence, type Candidate, type Evidence, type ProductAction, type ProvideEvidencePayload, type RequirementEvaluation, type Research } from "./research";

const COMPARISON_HOSTS = new Set([
  "akakce.com", "www.akakce.com",
  "fiyatgetir.com", "www.fiyatgetir.com",
]);

const SOURCE_LABELS: Record<string, string> = {
  akakce: "Akakçe",
  "akakçe": "Akakçe",
  fiyatgetir: "Fiyatgetir",
  amazon_tr: "Amazon Türkiye",
  gratis: "Gratis Türkiye",
  rossmann_tr: "Rossmann Türkiye",
  eveshop_tr: "Eve Shop",
};

const COMPARISON_NAMES = new Set(["akakce", "akakçe", "fiyatgetir"]);
const INVALID_RETAILER_HOST_RE = /(?:mystagingwebsite\.com|\.staging\.|^example\.(?:com|org|net)$|\.invalid$|\.local$|^localhost$)/i;
const PROMO_NOTE_RE = /(?:en\s+ucuz\s+.+?\s+fiyatlar[ıi]|taksit\s+ve\s+indirimleri\s+ka[çc][ıi]rma|akak[çc]e'?de\s+kar[şs][ıi]la[şs]t[ıi]r|fiyatlar[ıi]n[ıi]\s+kar[şs][ıi]la[şs]t[ıi]r)/i;
const HIDDEN_SPEC_KEYS = new Set(["seller_offer", "original_price", "discount_pct", "availability", "variants", "tags", "category", "brand"]);
const NOISY_SPEC_LABEL_RE = /(veri\s+kategorisi|işleme\s+amaç|isleme\s+amac|çerez|cerez|cookie|kvkk|gizlilik|aydınlatma|kargo|teslimat|iade|taksit|dönem|donem|aylık\s+tutar|aylik\s+tutar|^\d+\s*x\s*ay|^(?:tags|etiketler|ürün|urun|market|stok\s+durumu|sku|asin|barkod|gtin|ean)$)/i;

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

function safeHttpUrl(url?: string | null): string | null {
  if (!url) return null;
  try {
    const parsed = new URL(url);
    return parsed.protocol === "http:" || parsed.protocol === "https:" ? parsed.toString() : null;
  } catch {
    return null;
  }
}

function isInvalidStagingHost(url: string | null): boolean {
  if (!url) return false;
  try { return INVALID_RETAILER_HOST_RE.test(new URL(url).hostname.toLowerCase()); }
  catch { return false; }
}

function isComparisonHost(url: string | null): boolean {
  if (!url) return false;
  try { return COMPARISON_HOSTS.has(new URL(url).hostname.toLowerCase()); }
  catch { return false; }
}

function isComparisonRedirectUrl(url: string | null): boolean {
  if (!url) return false;
  try {
    const parsed = new URL(url);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return false;
    return COMPARISON_HOSTS.has(parsed.hostname.toLowerCase()) && parsed.pathname.toLowerCase().startsWith("/redirect/market");
  } catch {
    return false;
  }
}

function isTrueDirectOfferUrl(url: string | null): boolean {
  if (!url) return false;
  try {
    const parsed = new URL(url);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return false;
    const host = parsed.hostname.toLowerCase();
    if (INVALID_RETAILER_HOST_RE.test(host)) return false;
    if (COMPARISON_HOSTS.has(host)) return false;
    return parsed.pathname.replace(/\/+$/, "").length > 0;
  } catch {
    return false;
  }
}

function prettySourceName(raw?: string | null): string | null {
  if (!raw) return null;
  const clean = raw.trim();
  if (!clean) return null;
  const key = clean.toLowerCase();
  if (SOURCE_LABELS[key]) return SOURCE_LABELS[key];
  if (clean.includes(".") && clean.startsWith("http")) return sourceName(clean);
  return clean;
}

function cleanAvailability(raw?: string | null): string | null {
  if (!raw) return null;
  const low = raw.trim().toLowerCase();
  if (!low) return null;
  if (low.endsWith("/instock") || ["instock", "in stock", "in_stock", "stokta", "available"].includes(low)) return "In stock";
  if (low.endsWith("/outofstock") || low.endsWith("/soldout") || ["outofstock", "out of stock", "out_of_stock", "soldout", "sold out", "stokta yok", "tükendi"].includes(low)) return "Out of stock";
  if (low.endsWith("/limitedavailability") || ["limitedavailability", "limited stock", "sınırlı stok"].includes(low)) return "Limited stock";
  if (low.endsWith("/preorder") || ["preorder", "pre-order", "ön sipariş"].includes(low)) return "Pre-order";
  if (low.startsWith("http://") || low.startsWith("https://") || low.includes("schema.org")) return null;
  return raw.trim();
}

function formatTry(value: number): string {
  return `${Math.round(value).toLocaleString("en-US")} TL`.replace(/,/g, ".");
}

function formatList(items: string[]): string {
  if (items.length <= 1) return items[0] ?? "";
  return new Intl.ListFormat("en", { style: "long", type: "conjunction" }).format(items);
}

function isNoisySpec(attr: AttributeEvidence): boolean {
  const key = (attr.key ?? attr.name).toLowerCase();
  const val = attr.value.trim();
  if (!val || val.length > 120 || HIDDEN_SPEC_KEYS.has(key)) return true;
  if (NOISY_SPEC_LABEL_RE.test(attr.name)) return true;
  if (/^(?:https?:\/\/|[-–—]+$|yok$|n\/a$|belirtilmemiş$|belirtilmemis$)/i.test(val) || /schema\.org/i.test(val)) return true;
  return false;
}

type OfferRow = {
  retailer: string;
  priceValue: number | null;
  priceText: string;
  url: string | null;
  isDirect: boolean;
  availability?: string | null;
};

function parseOfferPrice(raw: unknown): number | null {
  if (typeof raw === "number" && Number.isFinite(raw)) return raw;
  if (typeof raw !== "string") return null;
  const m = raw.match(/(\d[\d.,]*)\s*TL/i);
  if (!m) return null;
  const rawNum = m[1];
  const normalized = rawNum.includes(",") && rawNum.includes(".")
    ? rawNum.replace(/\./g, "").replace(",", ".")
    : /,\d{3}(?:$|\D)/.test(rawNum)
      ? rawNum.replace(/,/g, "")
      : /\.\d{3}(?:$|\D)/.test(rawNum)
        ? rawNum.replace(/\./g, "")
        : rawNum.replace(",", ".");
  const num = Number(normalized);
  return Number.isFinite(num) ? num : null;
}

function resolveOffersAndProvenance(item: Candidate, price?: Evidence) {
  const priceUrl = safeHttpUrl(price?.source_url);
  const itemUrl = safeHttpUrl(item.product_url);
  const explicitDirect = safeHttpUrl(item.retailer_product_url);
  const explicitComp = safeHttpUrl(item.comparison_product_url);

  const comparisonUrl = explicitComp && isComparisonHost(explicitComp) && !isComparisonRedirectUrl(explicitComp)
    ? explicitComp
    : [itemUrl, priceUrl, ...(item.source_urls ?? []).map(safeHttpUrl)].find((u): u is string => Boolean(u && isComparisonHost(u) && !isComparisonRedirectUrl(u))) ?? null;

  const rawRetailer = (item.retailer_name || item.seller || "").trim();
  const retailerName = rawRetailer && !COMPARISON_NAMES.has(rawRetailer.toLowerCase()) ? rawRetailer : null;

  const discoveredList = [
    ...(item.discovery_sources ?? []),
    ...(item.discovery_source ? [item.discovery_source] : []),
    ...(item.source_name ? [item.source_name] : []),
    ...(comparisonUrl ? [sourceName(comparisonUrl).split(".")[0]] : []),
  ]
    .map(prettySourceName)
    .filter((v): v is string => Boolean(v));
  const discoverySources = [...new Set(discoveredList)];
  if (!discoverySources.length && retailerName) discoverySources.push(retailerName);
  const comparisonDiscoverySources = discoverySources.filter(s => COMPARISON_NAMES.has(s.toLowerCase()));

  const rawAvail = item.availability ?? item.attributes.find(a => a.key === "availability" && a.verification === "verified")?.value;
  const verifiedAvailability = cleanAvailability(rawAvail);

  const offersByRetailer = new Map<string, OfferRow>();
  const addOffer = (row: OfferRow) => {
    const key = row.retailer.trim().toLowerCase();
    if (!key || COMPARISON_NAMES.has(key)) return;
    const prev = offersByRetailer.get(key);
    if (!prev) {
      offersByRetailer.set(key, row);
      return;
    }
    const betterLink = row.isDirect && !prev.isDirect;
    const sameLinkCheaper = row.isDirect === prev.isDirect && (row.priceValue ?? Number.MAX_SAFE_INTEGER) < (prev.priceValue ?? Number.MAX_SAFE_INTEGER);
    if (betterLink || sameLinkCheaper) {
      offersByRetailer.set(key, row);
    }
  };

  if (item.offers && item.offers.length > 0) {
    for (const off of item.offers) {
      const candidateUrl = safeHttpUrl(off.retailer_product_url);
      const isDirect = Boolean(off.is_direct && candidateUrl && isTrueDirectOfferUrl(candidateUrl));
      const cleanName = off.retailer_name?.trim();
      if (!cleanName) continue;
      addOffer({
        retailer: cleanName,
        priceValue: Number.isFinite(off.price_try) ? off.price_try : null,
        priceText: Number.isFinite(off.price_try) ? formatTry(off.price_try) : "Price unavailable",
        url: isDirect ? candidateUrl : null,
        isDirect,
        availability: cleanAvailability(off.availability),
      });
    }
  } else {
    const directUrl = explicitDirect && isTrueDirectOfferUrl(explicitDirect)
      ? explicitDirect
      : [priceUrl, itemUrl].find((u): u is string => Boolean(u && isTrueDirectOfferUrl(u))) ?? null;
    if (retailerName || directUrl) {
      addOffer({
        retailer: retailerName || sourceName(directUrl!),
        priceValue: price?.value ?? null,
        priceText: price && price.value !== null ? formatTry(price.value) : "Price unavailable",
        url: directUrl,
        isDirect: Boolean(directUrl),
        availability: verifiedAvailability,
      });
    }
    for (const attr of item.attributes) {
      if (attr.key !== "seller_offer") continue;
      const retailer = (attr.source_label || attr.value.split(":")[0] || "").trim();
      if (!retailer) continue;
      const parsedPrice = parseOfferPrice(attr.normalized_value ?? attr.value);
      const rounded = parsedPrice && Number.isFinite(parsedPrice) ? Math.round(parsedPrice) : null;
      const rawOfferUrl = safeHttpUrl(attr.source_url);
      const isDirect = Boolean(rawOfferUrl && isTrueDirectOfferUrl(rawOfferUrl));
      addOffer({
        retailer,
        priceValue: parsedPrice,
        priceText: rounded ? formatTry(rounded) : attr.value,
        url: isDirect ? rawOfferUrl : null,
        isDirect,
      });
    }
  }

  const allOffers = [...offersByRetailer.values()].sort(
    (a, b) => (a.priceValue ?? Number.MAX_SAFE_INTEGER) - (b.priceValue ?? Number.MAX_SAFE_INTEGER)
      || (a.isDirect === b.isDirect ? 0 : a.isDirect ? -1 : 1),
  );
  const directOffers = allOffers.filter(o => o.isDirect && o.url);
  const primaryOffer = allOffers[0] ?? null;
  const bestDirectOffer = directOffers[0] ?? null;
  const comparisonSource = (comparisonUrl ? prettySourceName(sourceName(comparisonUrl).split(".")[0]) : null)
    || comparisonDiscoverySources[0]
    || discoverySources[0]
    || "comparison site";

  // Deduplicated price history (separate from current offer)
  const historyMap = new Map<string, { dateLabel: string; priceLabel: string; timestamp: number }>();
  for (const ev of item.evidence) {
    if (ev.field !== "price_try" || ev.value === null) continue;
    const ts = new Date(ev.checked_at).getTime();
    if (!Number.isFinite(ts)) continue;
    const day = ev.checked_at.slice(0, 10);
    const key = `${day}|${Math.round(ev.value)}`;
    if (!historyMap.has(key)) {
      historyMap.set(key, {
        dateLabel: new Date(ts).toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric" }),
        priceLabel: formatTry(ev.value),
        timestamp: ts,
      });
    }
  }
  const priceHistory = [...historyMap.values()].sort((a, b) => b.timestamp - a.timestamp);
  const showPriceHistory = priceHistory.length >= 2 || (priceHistory.length === 1 && Date.now() - priceHistory[0].timestamp > 86_400_000);

  return {
    retailerName: primaryOffer?.retailer ?? retailerName,
    primaryOffer,
    bestDirectOffer,
    allOffers: allOffers.slice(0, 6),
    directOffers: directOffers.slice(0, 3),
    comparisonUrl,
    comparisonSource,
    discoverySources,
    comparisonDiscoverySources,
    verifiedAvailability,
    priceHistory: showPriceHistory ? priceHistory : [],
  };
}

function buildCleanSpecs(item: Candidate, screen?: Evidence): Array<{ label: string; value: string; note?: string }> {
  const rows: Array<{ label: string; value: string; note?: string }> = [];
  const seen = new Set<string>();
  const add = (label: string, value: string, note?: string) => {
    const cleanLabel = readable(label).replace(/^[:\s-]+/, "").replace(/^./, c => c.toUpperCase());
    const cleanValue = value.trim().replace(/^[:\s-]+/, "");
    const key = `${cleanLabel.toLowerCase()}|${cleanValue.toLowerCase()}`;
    if (!cleanValue || seen.has(key)) return;
    seen.add(key);
    rows.push({ label: cleanLabel, value: cleanValue, note });
  };

  if (item.brand) add("Brand", item.brand);
  if (item.model_code && /[A-Za-z]/.test(item.model_code) && !/^\d+$/.test(item.model_code)) {
    add("Model", item.model_code);
  }
  if (screen && screen.value !== null) {
    add("Screen size", `${screen.value} in`, screen.verification !== "verified" ? screen.verification : undefined);
  }

  for (const attr of item.attributes) {
    if (isNoisySpec(attr)) continue;
    const note = attr.verification === "conflicting" ? "sources disagree" : attr.verification === "inferred" ? "inferred" : undefined;
    add(attr.name, attr.value, note);
    if (rows.length >= 12) break;
  }
  return rows;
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
  const hardChecks = checks.filter(c => c.kind === "hard");
  const evalResult = (check: RequirementEvaluation): "MATCH" | "UNKNOWN" | "CONTRADICT" =>
    check.result ?? (check.outcome === "pass" ? "MATCH" : check.outcome === "fail" ? "CONTRADICT" : "UNKNOWN");
  const matchedChecks = hardChecks.filter(c => evalResult(c) === "MATCH");
  const unknownChecks = hardChecks.filter(c => evalResult(c) === "UNKNOWN");
  const contradictedChecks = hardChecks.filter(c => evalResult(c) === "CONTRADICT");
  const pending = [...new Set(unknownChecks.map(c => checkName(c.requirement)))];
  const offerInfo = resolveOffersAndProvenance(item, price);
  const cleanSpecs = buildCleanSpecs(item, screen);
  const origPriceAttr = item.original_price_try && price?.value && item.original_price_try > price.value
    ? item.original_price_try : null;
  const features = item.attributes.filter(a => !isNoisySpec(a) && a.verification === "verified" && a.value.length < 35)
    .map(a => /^(resolution|panel technology|operating system)$/i.test(readable(a.name))
      ? a.value : `${readable(a.name)} ${a.value}`);
  const highlights = [...new Set(features)].slice(0, 3);
  const conflicts = [...new Set(item.attributes.filter(a => a.verification === "conflicting").map(a => readable(a.name)))];
  const identifiers = [item.brand, item.model_code && /[A-Za-z]/.test(item.model_code) ? item.model_code : null].filter(value =>
    value && !item.name.toLowerCase().includes(value.toLowerCase()));
  const detailsId = "details-" + item.id;
  const evalBadge = item.evaluation_status ?? (
    item.status === "eliminated" ? "EXCLUDE"
      : item.status === "pending" ? "PENDING"
        : hardChecks.length > 0 ? "MATCH" : null
  );
  const status = item.dismissed ? "Excluded by you" : selected ? "Your choice" : evalBadge === "MATCH"
    ? (item.status === "shortlisted" ? "MATCH · Shortlisted" : "MATCH · All requested features confirmed")
    : evalBadge === "PENDING"
      ? "PENDING · Needs verification"
      : evalBadge === "EXCLUDE"
        ? "EXCLUDE · Feature mismatch"
        : {
          pending: "Needs checking", eliminated: "Not a match", active: "Matches your search", shortlisted: "Shortlisted",
        }[item.status];
  const fields = pending.map(name => name === "Price" || name === "Screen size" ? name.toLowerCase() : name);
  const reason = item.status === "pending" && pending.length
    ? `Verify ${new Intl.ListFormat("en").format(fields)} before choosing.`
    : !canChoose ? readable(item.reason) : "";
  const fmtCheckChip = (check: RequirementEvaluation) => {
    const lbl = checkName(check.requirement);
    const det = check.detected_value && check.detected_value !== "Unknown" ? ` (${check.detected_value})` : "";
    return `${lbl}${det}`;
  };
  const sentimentLabel = item.overall_review_sentiment === "positive"
    ? "Positive"
    : item.overall_review_sentiment === "negative"
      ? "Negative"
      : item.overall_review_sentiment === "mixed"
        ? "Mixed"
        : null;
  const lowReviewConfidence = (item.review_analysis_confidence !== null && item.review_analysis_confidence !== undefined && item.review_analysis_confidence < 0.55)
    || (item.review_count !== null && item.review_count !== undefined && item.review_count > 0 && item.review_count <= 2);
  const sourceSummary = (() => {
    if (offerInfo.comparisonDiscoverySources.length > 0) {
      return `Price discovered via ${formatList(offerInfo.comparisonDiscoverySources)}.`;
    }
    const srcText = offerInfo.discoverySources.length ? formatList(offerInfo.discoverySources) : "configured sources";
    return `Direct retailer source: ${srcText}.`;
  })();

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
            : (offerInfo.retailerName
              ? <span>Retailer: {offerInfo.retailerName}</span>
              : offerInfo.comparisonDiscoverySources[0] && <span>via {offerInfo.comparisonDiscoverySources[0]}</span>)}
        </div>
      </div>
      {item.listing_id && !item.withdrawn && <small>Condition and specifications are reported by the seller.</small>}
      <div className="product-fit">
        <strong className={"state " + item.status}>
          {status}{item.manual_decision === "match" ? " · confirmed by you" : ""}
        </strong>
        {reason && <span>{reason}</span>}
        {conflicts.length > 0 && <span>Sources disagree on {conflicts.join(", ")}.</span>}
        {item.preference_matches.length > 0 && <span>Matches your preferences for {item.preference_matches.map(readable).join(", ")}.</span>}
        {!item.listing_id && offerInfo.comparisonDiscoverySources.length > 0 && (
          <span className="product-discovery-attribution">
            Price discovered via {formatList(offerInfo.comparisonDiscoverySources)}
          </span>
        )}
      </div>
      {!item.dismissed && hardChecks.length > 0 && (
        <dl className="feature-eval-summary" aria-label="Feature match summary">
          {matchedChecks.length > 0 && (
            <div className="eval-row eval-match">
              <dt>Matched</dt>
              <dd>{[...new Set(matchedChecks.map(fmtCheckChip))].join(", ")}</dd>
            </div>
          )}
          {unknownChecks.length > 0 && (
            <div className="eval-row eval-unknown">
              <dt>Unknown</dt>
              <dd>{[...new Set(unknownChecks.map(c => checkName(c.requirement)))].join(", ")}</dd>
            </div>
          )}
          {contradictedChecks.length > 0 && (
            <div className="eval-row eval-contradict">
              <dt>Contradicted</dt>
              <dd>{[...new Set(contradictedChecks.map(fmtCheckChip))].join(", ")}</dd>
            </div>
          )}
        </dl>
      )}
      {!item.listing_id && offerInfo.directOffers.length > 1 && (
        <ul className="card-direct-offers" aria-label="Direct retailer offers">
          {offerInfo.directOffers.map((off) => (
            <li key={`${off.retailer}-${off.priceText}`}>
              <span className="offer-row-retailer">{off.retailer}</span>
              <strong className="offer-row-price">{off.priceText}</strong>
              <a href={off.url!} target="_blank" rel="noopener noreferrer">
                Visit {off.retailer} <WorkspaceIcon name="external" />
              </a>
            </li>
          ))}
        </ul>
      )}
      <div className="product-tools">
        {!item.listing_id && (
          offerInfo.bestDirectOffer?.url ? (
            <a
              className="product-store-cta"
              href={offerInfo.bestDirectOffer.url}
              target="_blank"
              rel="noopener noreferrer"
            >
              Visit {offerInfo.bestDirectOffer.retailer} <WorkspaceIcon name="external" />
            </a>
          ) : offerInfo.comparisonUrl ? (
            <a
              className="product-store-cta product-store-comparison"
              href={offerInfo.comparisonUrl}
              target="_blank"
              rel="noopener noreferrer"
            >
              View on {offerInfo.comparisonSource} (comparison site) <WorkspaceIcon name="external" />
            </a>
          ) : (
            <span className="product-store-unavailable muted">Direct store link unavailable</span>
          )
        )}
        <button className="product-details-toggle" aria-expanded={inspectOpen} aria-controls={detailsId}
          onClick={() => setInspectOpen(open => !open)}>
          Details &amp; sources <WorkspaceIcon name="chevron" />
        </button>
        {item.dismissed ? (
          <button disabled={busy} onClick={() => onProductAction(item.id, "undo")}>Restore to results</button>
        ) : (
          <>
            {item.status === "pending" && (
              <button disabled={busy} onClick={() => onProductAction(item.id, "match", "Confirmed as a match by you.")}>
                Mark as match
              </button>
            )}
            {item.manual_decision === "match" && (
              <button className="subtle-action" disabled={busy} onClick={() => onProductAction(item.id, "undo")}>
                Undo match
              </button>
            )}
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
          {item.note && !PROMO_NOTE_RE.test(item.note) && <p>{item.note}</p>}
          {checks.length > 0 && <section>
            <h4>How it fits</h4>
            <ul className="product-checks">
              {Array.from(groupChecks(checks), ([name, group]) => {
                const failed = group.some(check => check.outcome === "fail");
                const unknown = group.some(check => check.outcome === "pending");
                const seenDomains = new Set<string>();
                const urls = group
                  .flatMap(check => check.source_urls)
                  .filter(url => safeHttpUrl(url) && !isInvalidStagingHost(url))
                  .filter(url => {
                    const dom = sourceName(url);
                    if (seenDomains.has(dom)) return false;
                    seenDomains.add(dom);
                    return true;
                  });
                return (
                  <li key={name}>
                    <strong>{name}</strong>
                    <span className={failed ? "check-badge check-contradict" : unknown ? "check-badge check-unknown" : "check-badge check-match"}>
                      {failed ? "CONTRADICT" : unknown ? "UNKNOWN" : "MATCH"}
                    </span>
                    {group[0]?.requested_value && (
                      <small>
                        Requested: {group[0].requested_value}
                        {group[0].detected_value ? ` · Detected: ${group[0].detected_value}` : ""}
                      </small>
                    )}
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

          {!item.listing_id && (
            <section className="detail-section">
              <h4>Retailer offers</h4>
              {offerInfo.allOffers.length > 0 ? (
                <ul className="offer-row-list">
                  {offerInfo.allOffers.map((off, idx) => (
                    <li key={`${off.retailer}-${off.priceText}`}>
                      <span className="offer-row-retailer">
                        {off.retailer}
                        {idx === 0 && origPriceAttr && (
                          <small className="muted"> · <s>{formatTry(origPriceAttr)}</s></small>
                        )}
                        {idx === 0 && item.discount_pct && item.discount_pct > 0 && (
                          <span className="detail-discount">-{Math.round(item.discount_pct)}%</span>
                        )}
                        {(off.availability || (idx === 0 ? offerInfo.verifiedAvailability : null)) && (
                          <small className="muted"> · {off.availability || offerInfo.verifiedAvailability}</small>
                        )}
                      </span>
                      <strong className="offer-row-price">{off.priceText}</strong>
                      {off.isDirect && off.url ? (
                        <a href={off.url} target="_blank" rel="noopener noreferrer">
                          Visit {off.retailer} <WorkspaceIcon name="external" />
                        </a>
                      ) : offerInfo.comparisonUrl ? (
                        <a href={offerInfo.comparisonUrl} target="_blank" rel="noopener noreferrer">
                          View on {offerInfo.comparisonSource} (comparison site) <WorkspaceIcon name="external" />
                        </a>
                      ) : (
                        <span className="muted">Link unavailable</span>
                      )}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="muted">
                  {offerInfo.comparisonUrl ? (
                    <a href={offerInfo.comparisonUrl} target="_blank" rel="noopener noreferrer">
                      View on {offerInfo.comparisonSource} (comparison site) <WorkspaceIcon name="external" />
                    </a>
                  ) : "Direct store link unavailable."}
                </p>
              )}
            </section>
          )}

          {!item.listing_id && (
            <section className="detail-section review-summary-section">
              <h4>Customer reviews</h4>
              {item.review_summary ? (
                <div className="review-summary-card">
                  <div className="review-summary-meta">
                    {sentimentLabel && (
                      <span className={"review-sentiment sentiment-" + item.overall_review_sentiment}>
                        {sentimentLabel}
                      </span>
                    )}
                    {item.average_review_rating !== null && item.average_review_rating !== undefined && (
                      <strong className="review-rating-value">{item.average_review_rating.toFixed(1)} / 5</strong>
                    )}
                    {item.review_count !== null && item.review_count !== undefined && item.review_count > 0 && (
                      <span className="muted">{item.review_count.toLocaleString("en-US")} {item.review_count === 1 ? "review" : "reviews"}</span>
                    )}
                    {lowReviewConfidence && (
                      <span className="muted">Limited review sample</span>
                    )}
                  </div>
                  <p className="review-summary-text">{item.review_summary}</p>
                  {(item.positive_aspects?.length || item.negative_aspects?.length || item.common_complaints?.length) ? (
                    <dl className="review-aspects-list">
                      {item.positive_aspects && item.positive_aspects.length > 0 && (
                        <div>
                          <dt>Praised</dt>
                          <dd>{item.positive_aspects.join(", ")}</dd>
                        </div>
                      )}
                      {item.negative_aspects && item.negative_aspects.length > 0 && (
                        <div>
                          <dt>Drawbacks</dt>
                          <dd>{item.negative_aspects.join(", ")}</dd>
                        </div>
                      )}
                      {item.common_complaints && item.common_complaints.length > 0 && (
                        <div>
                          <dt>Common concerns</dt>
                          <dd>{item.common_complaints.join(", ")}</dd>
                        </div>
                      )}
                    </dl>
                  ) : null}
                  <small className="muted">Derived from customer reviews — separate from verified technical specifications.</small>
                </div>
              ) : item.average_review_rating !== null && item.average_review_rating !== undefined ? (
                <p className="muted">
                  Average rating: <strong>{item.average_review_rating.toFixed(1)} / 5</strong>
                  {item.review_count ? ` (${item.review_count.toLocaleString("en-US")} ratings)` : ""}. Individual written reviews were not publicly accessible on the source page.
                </p>
              ) : (
                <p className="muted">No public customer reviews were available on the checked source page.</p>
              )}
            </section>
          )}

          {cleanSpecs.length > 0 && (
            <section className="detail-section">
              <h4>Product information</h4>
              <dl className="product-spec-list">
                {cleanSpecs.map((spec) => (
                  <div key={`${spec.label}-${spec.value}`}>
                    <dt>{spec.label}</dt>
                    <dd>{spec.value}{spec.note && <small className="muted"> · {spec.note}</small>}</dd>
                  </div>
                ))}
              </dl>
            </section>
          )}

          <section className="detail-section">
            <h4>Comparison source</h4>
            <p className="product-source-summary muted">
              {sourceSummary}
              {!demo && offerInfo.comparisonUrl && offerInfo.bestDirectOffer?.url && offerInfo.comparisonUrl !== offerInfo.bestDirectOffer.url && (
                <>
                  {" "}
                  <a href={offerInfo.comparisonUrl} target="_blank" rel="noopener noreferrer">
                    Original comparison page
                  </a>
                </>
              )}
            </p>
          </section>

          {offerInfo.priceHistory.length > 0 && (
            <details className="product-price-history">
              <summary>Price History</summary>
              <ul>
                {offerInfo.priceHistory.map((entry) => (
                  <li key={`${entry.dateLabel}-${entry.priceLabel}`}>
                    <span>{entry.dateLabel}</span>
                    <strong>{entry.priceLabel}</strong>
                  </li>
                ))}
              </ul>
            </details>
          )}
        </>}
      </div>
    </article>
  );
}
