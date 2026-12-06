import type { Constraint, NeedsReply, Research } from "./research";

export const cloudProviders = [
  ["openai", "OpenAI"],
  ["anthropic", "Anthropic"],
  ["gemini", "Gemini"],
  ["mistral", "Mistral AI"],
  ["openrouter", "OpenRouter"],
] as const;

export type Provider = (typeof cloudProviders)[number][0];

export const providerModelSuggestions: Record<Provider, readonly string[]> = {
  openai: ["gpt-4o-mini", "gpt-4o", "o3-mini"],
  anthropic: ["claude-sonnet-4-20250514", "claude-3-5-haiku-latest"],
  gemini: ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-2.5-flash", "gemini-2.5-pro"],
  mistral: ["mistral-small-latest", "mistral-medium-latest", "mistral-large-latest", "codestral-latest", "ministral-8b-latest"],
  openrouter: ["openrouter/auto", "mistralai/mistral-small-3.1-24b-instruct", "openai/gpt-4o-mini"],
};

export const defaultCloudModels: Record<Provider, string> = {
  openai: "gpt-4o-mini",
  anthropic: "claude-sonnet-4-20250514",
  gemini: "gemini-3.5-flash-lite",
  mistral: "mistral-small-latest",
  openrouter: "openrouter/auto",
};

export function providerLabel(provider?: string | null): string {
  return cloudProviders.find(([key]) => key === provider)?.[1] ?? provider ?? "Cloud provider";
}

export type ModelStatus = {
  connected: boolean;
  mode?: "cloud" | "local" | null;
  provider?: Provider | null;
  model?: string | null;
  has_api_key?: boolean;
  expires_at?: string | null;
};

export type ModelInput =
  | { mode: "cloud"; provider: Provider; model?: string | null; api_key: string }
  | { mode: "local"; base_url: string; model?: string | null; api_key: string | null };

export type ModelProfile =
  | { mode: "cloud"; provider: Provider; model?: string | null; base_url?: null }
  | { mode: "local"; base_url: string; model?: string | null; provider?: null };

export type ModelSource = { url: string; text: string; checked: boolean };

export interface AgentAnalysis {
  status: "awaiting_confirmation" | "ready";
  specialists: {
    name: "specifications" | "prices" | "experiences";
    status: "completed" | "unavailable";
    candidate_ids: string[];
    missing_review_evidence?: { candidate_id: string; preference: string }[];
  }[];
  compatibility: {
    candidate_id: string;
    status: "eligible" | "incompatible" | "pending";
    checks: {
      constraint: Constraint;
      requirement?: string | null;
      outcome: "pass" | "fail" | "pending";
      reason: string;
      evidence_ids: string[];
    }[];
  }[];
  advice: {
    eligible_candidate_ids: string[];
    pending_candidate_ids: string[];
    incompatible_candidate_ids: string[];
    next_step: "add_candidates" | "compare_candidates" | "verify_evidence" | "review_candidate" | "review_constraints" | "review_decisions";
    tradeoffs: {
      field: "price_try" | "screen_inches";
      candidate_ids: [string, string];
      description: string;
      evidence_ids: string[];
    }[];
    preference_findings: {
      id: string;
      candidate_id: string;
      preference: string;
      summary: string;
      source_url: string;
      checked_at: string;
    }[];
    user_confirmation_required: true;
  } | null;
}

export interface AgentAnalysisResult {
  research: Research;
  report: AgentAnalysis;
  explanation: string | null;
  explanation_error: string | null;
}

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch("/api/agent-model" + path, { cache: "no-store", ...options });
  const result = await response.json().catch(() => null);
  if (!response.ok || !result) {
    throw new Error(typeof result?.detail === "string" ? result.detail : "The agent API did not respond.");
  }
  return result as T;
}

export const getModelStatus = (signal?: AbortSignal) => request<ModelStatus>("/session", { signal });
export const connectModel = (payload: ModelInput) => request<ModelStatus>("/session", {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(payload),
});
export const testModelSession = () => request<ModelStatus>("/session/test", { method: "POST" });
export const disconnectModel = () => request<ModelStatus>("/session", { method: "DELETE" });
export const listModelProfiles = (signal?: AbortSignal) => request<ModelProfile[]>("/profiles", { signal });
export const saveModelProfile = (profile: ModelProfile) => request<ModelProfile[]>("/profiles", post(profile));
export const removeModelProfile = (profile: ModelProfile) => request<ModelProfile[]>("/profiles/remove", post(profile));
export const draftWithModel = (message: string, test = false) => request<Research>("/research", post({ request: message, test }));
export const replyWithModel = (id: string, payload: NeedsReply) =>
  request<Research>("/research/" + encodeURIComponent(id) + "/needs-reply", post(payload));
export const runWithModel = (id: string, sources?: ModelSource[]) =>
  request<Research>("/research/" + encodeURIComponent(id) + "/run", sources ? post({ sources }) : { method: "POST" });
export const analyzeResearch = (id: string, explain: boolean, signal?: AbortSignal) =>
  request<AgentAnalysisResult>("/research/" + encodeURIComponent(id) + "/analysis", { ...post({ explain }), signal });

function post(payload: object): RequestInit {
  return { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) };
}
