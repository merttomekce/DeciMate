export const categories = [
  ["television", "Television"],
  ["laptop", "Laptop"],
  ["monitor", "Monitor"],
  ["headphones", "Headphones"],
  ["smartphone", "Smartphone"],
  ["other", "Other"],
] as const;

export type Category = (typeof categories)[number][0];
export type CandidateStatus = "active" | "pending" | "eliminated" | "shortlisted";

export interface Brief {
  category: Category;
  budget_try: number | null;
  min_screen_inches: number | null;
  preferences: string[];
}

export interface Evidence {
  id: string;
  field: "price_try" | "screen_inches";
  value: number | null;
  verification: "verified" | "unverified" | "unknown" | "conflicting";
  source_label: string;
  source_url: string | null;
  quote?: string | null;
  checked_at: string;
  mode: "fixture" | "manual" | "live";
}

export interface Candidate {
  id: string;
  name: string;
  note: string;
  model_code?: string | null;
  evidence: Evidence[];
  status: CandidateStatus;
  failed_constraints: ("budget" | "screen")[];
  reason: string;
  can_undo: boolean;
}

export interface ResearchSummary {
  id: string;
  request: string;
  category: Category;
}

export interface Research {
  id: string;
  request: string;
  mode: "demo" | "model";
  brief: Brief;
  follow_up: string | null;
  confirmed: boolean;
  researched: boolean;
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

export function evidenceValue(item?: Evidence): string {
  if (!item || item.value === null) return item?.verification === "conflicting" ? "Conflicting" : "Unknown";
  const value = item.field === "price_try" ? item.value.toLocaleString() + " TL" : item.value + " in";
  if (item.verification !== "verified") return value + " · " + item.verification;
  const historical = item.field === "price_try" && Date.now() - new Date(item.checked_at).getTime() > 86_400_000;
  return value + (historical ? " · historical" : "");
}

export function categoryLabel(category: Category): string {
  return categories.find(([key]) => key === category)?.[1] ?? "Other";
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
  const response = await fetch(base + path, options);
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
export const openResearch = (id: string, signal?: AbortSignal) =>
  request<Research>("/" + encodeURIComponent(id), { signal });
export const draftResearch = (message: string) => request<Research>("", json("POST", { request: message }));
export const saveBrief = (id: string, brief: Brief) =>
  request<Research>("/" + id + "/brief", json("PUT", brief));
export const saveDecision = (id: string, candidateId: string, action: "eliminate" | "shortlist" | "undo", reason?: string) =>
  request<Research>("/" + id + "/candidates/" + candidateId + "/decision", json("POST", { action, reason }));
export const saveSelection = (id: string, candidateId: string | null) =>
  request<Research>("/" + id + "/selection", json("PUT", { candidate_id: candidateId }));
export const addCandidate = (id: string, candidate: ManualCandidate) =>
  request<Research>("/" + id + "/candidates", json("POST", candidate));
export const evidenceLink = (id: string, evidenceId: string) =>
  base + "/" + id + "/evidence/" + encodeURIComponent(evidenceId);

export async function runResearch(id: string, onProgress: (message: string) => void): Promise<Research> {
  const response = await fetch(base + "/" + id + "/run", { method: "POST" });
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

export interface ReviewPassage {
  id: string;
  document_id: string;
  position: number;
  model_code: string;
  source_url: string;
  checked_at: string;
  kind: "review" | "offer" | "specification";
  mode: Evidence["mode"];
  text: string;
}

export interface ReviewFinding {
  summary: string | null;
  review_count: number;
  citations: ReviewPassage[];
}

export interface ReviewTheme {
  label: string;
  positive: ReviewFinding;
  negative: ReviewFinding;
}

export const reviewPassages = (id: string, model: string, signal: AbortSignal) =>
  request<ReviewPassage[]>(`/${encodeURIComponent(id)}/passages?${new URLSearchParams({model_code: model})}`, {signal});

export const reviewThemes = (id: string, model: string, method: "fixture" | "model", signal: AbortSignal) =>
  request<{themes: ReviewTheme[]}>(`/${encodeURIComponent(id)}/review-summary?${new URLSearchParams({model_code: model, method})}`, {signal});
