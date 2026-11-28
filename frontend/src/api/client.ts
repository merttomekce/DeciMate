import type {
  Brief,
  Candidate,
  ChatMessage,
  ChatResponse,
  DecisionEvent,
  DecisionMapData,
  EvidenceItem,
  LLMProviderInfo,
  LLMStatus,
  Operator,
  RequirementKind,
  ResearchRun,
  RestoreSnapshot,
  SessionSummary,
  Suggestion,
  UserRunProgressEvent,
} from "./types";

export class ApiError extends Error {
  code: string;
  status: number;
  details: Record<string, unknown>;

  constructor(message: string, status: number, code = "error", details: Record<string, unknown> = {}) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export async function apiRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const res = await fetch(path, {
    ...init,
    headers,
    credentials: "include",
    cache: "no-store",
  });
  if (!res.ok) {
    let payload: unknown = null;
    try {
      payload = await res.json();
    } catch {
      throw new ApiError(`HTTP ${res.status}`, res.status);
    }
    if (typeof payload === "object" && payload !== null && "error" in payload) {
      const err = (payload as { error: { code?: string; message?: string; details?: Record<string, unknown> } }).error;
      throw new ApiError(err.message ?? `HTTP ${res.status}`, res.status, err.code ?? "error", err.details ?? {});
    }
    throw new ApiError(`HTTP ${res.status}`, res.status);
  }
  return (await res.json()) as T;
}

export const api = {
  health: () => apiRequest<{ status: string }>("/api/health"),

  listProviders: () =>
    apiRequest<{
      cloud: LLMProviderInfo[];
      local: { description: string; example_base_url: string; example_model: string };
    }>("/api/v1/llm/providers"),
  getLlmStatus: () => apiRequest<LLMStatus>("/api/v1/llm"),
  configureLlm: (body: {
    mode: "local" | "cloud";
    model: string;
    provider?: string;
    base_url?: string;
    api_key?: string;
  }) => apiRequest<LLMStatus>("/api/v1/llm", { method: "PUT", body: JSON.stringify(body) }),
  testLlm: () =>
    apiRequest<{ reachable: boolean; json_output_works: boolean; latency_ms?: number | null; error?: string | null }>("/api/v1/llm/test", {
      method: "POST",
    }),
  disconnectLlm: () => apiRequest<LLMStatus>("/api/v1/llm", { method: "DELETE" }),

  listSessions: () => apiRequest<SessionSummary[]>("/api/v1/sessions"),
  createSession: (title?: string) =>
    apiRequest<SessionSummary>("/api/v1/sessions", { method: "POST", body: JSON.stringify({ title: title || undefined }) }),
  restoreSession: (sid: string) => apiRequest<RestoreSnapshot>(`/api/v1/sessions/${sid}/restore`),
  listMessages: (sid: string) => apiRequest<ChatMessage[]>(`/api/v1/sessions/${sid}/messages`),
  sendMessage: (sid: string, content: string) =>
    apiRequest<ChatResponse>(`/api/v1/sessions/${sid}/messages`, { method: "POST", body: JSON.stringify({ content }) }),

  getBrief: (sid: string) => apiRequest<Brief>(`/api/v1/sessions/${sid}/brief`),
  patchBrief: (sid: string, patch: { category?: string; usage?: string[]; notes?: string[] }) =>
    apiRequest<Brief>(`/api/v1/sessions/${sid}/brief`, { method: "PATCH", body: JSON.stringify(patch) }),
  confirmBrief: (sid: string) => apiRequest<Brief>(`/api/v1/sessions/${sid}/brief/confirm`, { method: "POST" }),
  addRequirement: (
    sid: string,
    body: { attribute: string; label?: string; kind: RequirementKind; operator: Operator; value: unknown; unit?: string },
  ) => apiRequest<{ brief: Brief; events: DecisionEvent[] }>(`/api/v1/sessions/${sid}/requirements`, { method: "POST", body: JSON.stringify(body) }),
  patchRequirement: (
    sid: string,
    rid: string,
    patch: { kind?: RequirementKind; operator?: Operator; value?: unknown; unit?: string; label?: string },
  ) => apiRequest<{ brief: Brief; events: DecisionEvent[] }>(`/api/v1/sessions/${sid}/requirements/${rid}`, { method: "PATCH", body: JSON.stringify(patch) }),
  deleteRequirement: (sid: string, rid: string) =>
    apiRequest<{ brief: Brief; events: DecisionEvent[] }>(`/api/v1/sessions/${sid}/requirements/${rid}`, { method: "DELETE" }),

  startResearch: (
    sid: string,
    task: "initial_research" | "add_urls" | "refresh_prices" | "investigate" | "explain",
    urls: string[] = [],
    candidate_ids: string[] = [],
  ) =>
    apiRequest<ResearchRun>(`/api/v1/sessions/${sid}/research`, {
      method: "POST",
      body: JSON.stringify({ task, urls, candidate_ids }),
    }),
  listRuns: (sid: string) => apiRequest<ResearchRun[]>(`/api/v1/sessions/${sid}/research`),

  listCandidates: (sid: string) => apiRequest<Candidate[]>(`/api/v1/sessions/${sid}/candidates`),
  addCandidate: (sid: string, body: { name: string; brand?: string; model?: string; product_url?: string }) =>
    apiRequest<Candidate>(`/api/v1/sessions/${sid}/candidates`, { method: "POST", body: JSON.stringify(body) }),
  listEvidence: (sid: string, candidateId?: string) => {
    const qs = candidateId ? `?candidate_id=${encodeURIComponent(candidateId)}` : "";
    return apiRequest<EvidenceItem[]>(`/api/v1/sessions/${sid}/evidence${qs}`);
  },
  addEvidence: (
    sid: string,
    candidateId: string,
    body: {
      kind: "spec" | "offer" | "review_point" | "availability";
      key: string;
      value: unknown;
      source_type: string;
      source_url?: string;
      passage?: string;
    },
  ) =>
    apiRequest<{ evidence: EvidenceItem; candidate: Candidate }>(`/api/v1/sessions/${sid}/candidates/${candidateId}/evidence`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  decideCandidate: (
    sid: string,
    cid: string,
    body: { action: "eliminate" | "shortlist" | "unshortlist" | "reopen"; reason?: string; requirement_ids?: string[] },
  ) => apiRequest<{ candidate: Candidate; events: DecisionEvent[] }>(`/api/v1/sessions/${sid}/candidates/${cid}/decisions`, { method: "POST", body: JSON.stringify(body) }),
  reverseDecision: (sid: string, eventId: string, reason = "") =>
    apiRequest<{ candidate: Candidate; events: DecisionEvent[] }>(`/api/v1/sessions/${sid}/decisions/${eventId}/reverse`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),
  listSuggestions: (sid: string) => apiRequest<Suggestion[]>(`/api/v1/sessions/${sid}/suggestions`),
  approveSuggestion: (sid: string, suggestionId: string, reason = "") =>
    apiRequest<{ suggestion: Suggestion }>(`/api/v1/sessions/${sid}/suggestions/${suggestionId}/approve`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),
  rejectSuggestion: (sid: string, suggestionId: string, reason = "") =>
    apiRequest<{ suggestion: Suggestion }>(`/api/v1/sessions/${sid}/suggestions/${suggestionId}/reject`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),
  getDecisionMap: (sid: string) => apiRequest<DecisionMapData>(`/api/v1/sessions/${sid}/decision-map`),
  listDecisions: (sid: string) => apiRequest<DecisionEvent[]>(`/api/v1/sessions/${sid}/decisions`),
};

export function streamResearchRun(
  sid: string,
  runId: string,
  onEvent: (ev: UserRunProgressEvent) => void,
  onDone: () => void,
  onError: (msg: string) => void,
): () => void {
  const es = new EventSource(`/api/v1/sessions/${sid}/research/stream?run_id=${encodeURIComponent(runId)}`, {
    withCredentials: true,
  });
  const handle = (e: MessageEvent) => {
    try {
      const parsed = JSON.parse(e.data) as UserRunProgressEvent;
      onEvent(parsed);
      if (parsed.type === "run_finished") {
        es.close();
        onDone();
      }
    } catch {
      // ignore malformed frames
    }
  };
  for (const t of ["run_started", "progress", "run_finished"]) {
    es.addEventListener(t, handle as EventListener);
  }
  es.addEventListener("idle", () => {
    es.close();
    onDone();
  });
  es.onerror = () => {
    es.close();
    onError("Research stream interrupted.");
  };
  return () => es.close();
}
