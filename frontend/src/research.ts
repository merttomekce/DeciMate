import { apiFetch, demo } from "./demo";
import type { AgentStep, Progress, ProgressHandler } from "./hostedModels";
export const categories = [
  ["television", "Television"],
  ["laptop", "Laptop"],
  ["monitor", "Monitor"],
  ["headphones", "Headphones"],
  ["smartphone", "Smartphone"],
  ["other", "Other"],
] as const;

export type KnownCategory = (typeof categories)[number][0];
export type Category = string;
export type CandidateStatus = "active" | "pending" | "eliminated" | "shortlisted";
export type Constraint = "budget" | "screen" | "requirements";
export type Requirement = { name: string; value: string; required: boolean; comparison: "match" | "at_most" | "at_least" };

export interface Brief {
  category: Category;
  min_budget_try: number | null;
  budget_try: number | null;
  min_screen_inches: number | null;
  preferences: string[];
  use_cases: string[];
  requirements: Requirement[];
}

export interface Evidence {
  id: string;
  field: "price_try" | "screen_inches";
  value: number | null;
  verification: "verified" | "inferred" | "unverified" | "unknown" | "conflicting";
  source_label: string;
  source_url: string | null;
  quote?: string | null;
  checked_at: string;
  mode: "fixture" | "manual" | "live";
  raw_value?: string | null;
  unit?: string | null;
  confidence?: number | null;
}

export interface AttributeEvidence {
  id: string;
  name: string;
  value: string;
  verification: "verified" | "inferred" | "unverified" | "conflicting";
  source_label: string;
  source_url: string | null;
  quote?: string | null;
  key?: string | null;
  raw_name?: string | null;
  raw_value?: string | null;
  normalized_value?: number | string | boolean | null;
  unit?: string | null;
  checked_at?: string | null;
  confidence?: number | null;
}

export interface RequirementEvaluation {
  requirement: string;
  kind: "hard" | "preference";
  outcome: "pass" | "fail" | "pending";
  explanation: string;
  evidence_ids: string[];
  source_urls: string[];
  missing_information?: string | null;
  requested_value?: string | null;
  detected_value?: string | null;
  result?: "MATCH" | "UNKNOWN" | "CONTRADICT" | null;
  evaluated_at: string;
}

export interface CandidateOffer {
  retailer_name: string;
  price_try: number;
  retailer_product_url?: string | null;
  original_offer_url?: string | null;
  discovery_source?: string | null;
  availability?: string | null;
  is_direct: boolean;
}

export interface Candidate {
  id: string;
  listing_id?: string | null;
  withdrawn?: boolean;
  name: string;
  note: string;
  model_code?: string | null;
  brand?: string | null;
  gtin?: string | null;
  image_url?: string | null;
  seller?: string | null;
  product_url?: string | null;
  source_name?: string | null;
  discovery_source?: string | null;
  discovery_sources?: string[];
  retailer_name?: string | null;
  retailer_product_url?: string | null;
  comparison_product_url?: string | null;
  original_offer_url?: string | null;
  offers?: CandidateOffer[];
  category?: Category | null;
  currency?: string;
  original_price_try?: number | null;
  discount_pct?: number | null;
  variants?: string[];
  availability?: string | null;
  source_urls?: string[];
  evidence: Evidence[];
  attributes: AttributeEvidence[];
  evaluations?: RequirementEvaluation[];
  preference_matches: string[];
  evaluation_status?: "MATCH" | "PENDING" | "EXCLUDE" | null;
  review_summary?: string | null;
  overall_review_sentiment?: "positive" | "mixed" | "negative" | null;
  average_review_rating?: number | null;
  review_count?: number | null;
  positive_aspects?: string[];
  negative_aspects?: string[];
  common_complaints?: string[];
  review_analysis_confidence?: number | null;
  status: CandidateStatus;
  failed_constraints: Constraint[];
  reason: string;
  can_undo: boolean;
  on_shortlist: boolean;
  dismissed: boolean;
  manual_decision?: "match" | "exclude" | null;
}

export interface ResearchSummary {
  id: string;
  request: string;
  category: Category;
  shortlisted: number;
}

export type NeedsReply = { turn_count: number; answer: string | null; brief_version?: number };
export type NeedsField = "category" | "budget" | "screen" | "model" | "revision";

export type Activity = Progress & { turn?: number; started: number; finished?: number; failed?: boolean; count?: number };

export interface Research {
  activity?: Activity;
  agent_steps?: AgentStep[];
  id: string;
  request: string;
  title?: string;
  test: boolean;
  mode: "demo" | "model";
  result_source?: "all" | "used" | "other";
  budget_conversion?: string | null;
  brief: Brief;
  needs_field: NeedsField | null;
  needs_exhausted: boolean;
  follow_up: string | null;
  needs_turns: { field: NeedsField; question: string | null; answer: string | null; response?: string | null }[];
  brief_version: number;
  confirmed: boolean;
  researched: boolean;
  refresh_pending: boolean;
  discovery_status?: "idle" | "running" | "completed" | "failed";
  discovery_job_id?: string | null;
  discovery_turn_count?: number | null;
  discovery_error?: string | null;
  candidates: Candidate[];
  history: {
    id: string;
    at: string;
    reason: string;
    candidate_id: string | null;
    brief: Brief | null;
  }[];
  selection: string | null;
}

export interface ManualCandidate {
  name: string;
  model_code: string | null;
  source_url: string;
  price_try: number | null;
  screen_inches: number | null;
  note: string | null;
  source_checked: boolean;
}

export interface ProvideEvidencePayload {
  field: "price_try" | "screen_inches" | "attribute";
  attribute_name?: string;
  value: string;
  source_url: string;
  source_checked?: boolean;
}

export interface ComparisonCell {
  display: string;
  status: "verified" | "inferred" | "unverified" | "conflicting" | "unavailable" | string;
  source_url?: string | null;
  source_label?: string | null;
}

export interface ComparisonData {
  research_id: string;
  category: Category;
  candidates: Array<{
    id: string;
    name: string;
    brand?: string | null;
    review_documents: number;
    model_code?: string | null;
    image_url?: string | null;
    status: CandidateStatus;
    on_shortlist: boolean;
    product_url?: string | null;
  }>;
  rows: Array<{
    key: string;
    label: string;
    has_difference: boolean;
    cells: Record<string, ComparisonCell>;
  }>;
  stale_price_window_hours: number;
}

export function evidenceValue(item?: Evidence): string {
  if (!item || item.value === null) return item?.verification === "conflicting" ? "Conflicting" : "Unknown";
  const value = item.field === "price_try" ? item.value.toLocaleString() + " TL" : item.value + " in";
  if (item.verification !== "verified") return value + " · " + item.verification;
  const historical = item.field === "price_try" && Date.now() - new Date(item.checked_at).getTime() > 86_400_000;
  return value + (historical ? " · historical" : "");
}

export function categoryLabel(category: Category): string {
  const known = categories.find(([key]) => key === category)?.[1];
  if (known) return known;
  const clean = (category ?? "").trim();
  if (!clean || clean === "other") return "Other";
  return clean.charAt(0).toUpperCase() + clean.slice(1);
}

const base = "/api/research";

async function check(response: Response) {
  if (response.ok) return;
  const value = await response.json().catch(() => null);
  if (typeof value?.detail === "string") throw new Error(value.detail);
  if (Array.isArray(value?.detail)) throw new Error("Check the values in the form and try again.");
  throw new Error("The API did not respond. Check that the backend is running.");
}

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await apiFetch(base + path, options);
  await check(response);
  if (!response.headers.get("content-type")?.includes("application/json")) {
    throw new Error("The API did not respond. Check that the backend is running.");
  }
  return response.json() as Promise<T>;
}

function json(method: "POST" | "PUT", payload: object): RequestInit {
  return {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  };
}

export const listResearch = (signal: AbortSignal) => request<ResearchSummary[]>("", { signal });
export async function deleteResearch(id: string): Promise<void> {
  const response = await apiFetch(base + "/" + encodeURIComponent(id), { method: "DELETE" });
  await check(response);
}
export async function openResearch(id: string, signal?: AbortSignal) {
  if (!demo) return discoveryState(id, signal);
  return request<Research>("/" + encodeURIComponent(id), { signal });
}
export const draftResearch = (message: string, test = false) => request<Research>("", json("POST", { request: message, test }));
export const replyToNeeds = (id: string, payload: NeedsReply) =>
  request<Research>("/" + encodeURIComponent(id) + "/needs-reply", json("POST", payload));
export const saveBrief = (id: string, brief: Brief, version?: number) =>
  request<Research>("/" + id + "/brief" + (version === undefined ? "" : "?version=" + version), json("PUT", brief));
export const chooseResultSource = (id: string, source: string) =>
  request<Research>("/" + id + "/result-source/" + encodeURIComponent(source), { method: "PUT" });
export type ProductAction = "eliminate" | "shortlist" | "match" | "undo";
export const saveDecision = (id: string, candidateId: string, action: ProductAction, reason?: string) =>
  request<Research>("/" + id + "/candidates/" + encodeURIComponent(candidateId) + "/decision", json("POST", { action, reason }));
export const saveSelection = (id: string, candidateId: string | null) =>
  request<Research>("/" + id + "/selection", json("PUT", { candidate_id: candidateId }));
export const addCandidate = (id: string, candidate: ManualCandidate) =>
  request<Research>("/" + id + "/candidates", json("POST", candidate));
export const provideCandidateEvidence = (id: string, candidateId: string, payload: ProvideEvidencePayload) =>
  request<Research>("/" + encodeURIComponent(id) + "/candidates/" + encodeURIComponent(candidateId) + "/evidence", json("POST", payload));
export const recheckCandidate = (id: string, candidateId: string) =>
  request<Research>("/" + encodeURIComponent(id) + "/candidates/" + encodeURIComponent(candidateId) + "/recheck", { method: "POST" });
export const fetchComparison = (id: string, signal?: AbortSignal) =>
  request<ComparisonData>("/" + encodeURIComponent(id) + "/comparison", { signal });
export const evidenceLink = (id: string, evidenceId: string) =>
  base + "/" + id + "/evidence/" + encodeURIComponent(evidenceId);

async function discoveryState(id: string, signal?: AbortSignal) {
  const {job, research} = await request<{
    job: { id: string; status: string; progress_message: string; steps: AgentStep[];
           started_at: string; finished_at: string | null } | null;
    research: Research;
  }>("/" + encodeURIComponent(id) + "/discovery", {signal});
  if (job && job.id === research.discovery_job_id) {
    research.activity = {
      turn: research.discovery_turn_count ?? research.needs_turns.length,
      steps: job.steps ?? [], current: job.progress_message, started: Date.parse(job.started_at),
      finished: job.finished_at ? Date.parse(job.finished_at) : undefined,
      failed: job.status === "failed", count: research.candidates.length,
    };
  }
  return research;
}

export async function discoverProducts(current: Research, onProgress: (activity: Activity) => void,
  resume = false, signal?: AbortSignal): Promise<Research> {
  const started = Date.now();
  const onActivity: ProgressHandler = progress => onProgress({...progress, started, turn: current.needs_turns.length});
  if (!resume) {
    onActivity({steps: [], current: demo && current.mode === "demo" ? "Checking sample products" : "Starting search"});
    const options = {method: "POST", signal, onActivity};
    const state = await request<{research: Research}>("/" + encodeURIComponent(current.id) + "/discover", options);
    if (demo) {
      if (state.research.activity) onProgress(state.research.activity);
      return state.research;
    }
  }
  for (let i = 0; i < 180; i++) {
    const state = await discoveryState(current.id, signal);
    if (state.activity) onProgress(state.activity);
    if (!state.activity || state.activity.finished !== undefined) {
      if (state.activity?.failed && !state.candidates.length) {
        throw new Error("No products found from the available sources. Please retry.");
      }
      return state;
    }
    await new Promise(resolve => setTimeout(resolve, 500));
  }
  throw new Error("Product discovery is still running. Reopen this session shortly to view results.");
}

export async function runResearch(id: string, onProgress: (message: string) => void): Promise<Research> {
  const response = await apiFetch(base + "/" + id + "/run", { method: "POST" });
  await check(response);
  const reader = response.body?.getReader();
  if (!reader || !response.headers.get("content-type")?.includes("text/event-stream")) {
    throw new Error("The API did not open a research stream.");
  }

  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let boundary = buffer.indexOf("\n\n");
      while (boundary >= 0) {
        const [event, data] = buffer.slice(0, boundary).split("\n");
        buffer = buffer.slice(boundary + 2);
        if (data?.startsWith("data: ")) {
          const payload = JSON.parse(data.slice(6));
          if (event === "event: progress") onProgress(payload.message);
          if (event === "event: error") throw new Error(payload.message);
          if (event === "event: complete") return payload as Research;
        }
        boundary = buffer.indexOf("\n\n");
      }
    }
  } finally {
    reader.releaseLock();
  }
  throw new Error("Research stopped early. Open the saved session to check its state.");
}
