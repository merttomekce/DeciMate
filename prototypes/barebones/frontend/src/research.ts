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
  verification: "verified" | "unknown" | "conflicting";
  source_label: string;
  source_url: string | null;
  checked_at: string;
  mode: "fixture" | "live";
}

export interface Candidate {
  id: string;
  name: string;
  note: string;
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
  brief: Brief;
  follow_up: string | null;
  confirmed: boolean;
  researched: boolean;
  candidates: Candidate[];
  history: { id: string; at: string; reason: string; candidate_id: string | null }[];
  selection: string | null;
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
