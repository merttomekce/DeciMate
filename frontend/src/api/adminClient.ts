import { apiRequest } from "./client";

export interface AdminExecutionRecord {
  id: string;
  run_id: string | null;
  research_id: string;
  seq: number;
  step: string;
  agent_name: string;
  status: "pending" | "running" | "completed" | "failed" | "skipped" | string;
  parent_execution_id: string | null;
  input_data: Record<string, unknown>;
  output_data: Record<string, unknown>;
  intermediate_results: Record<string, unknown>;
  sources: Array<Record<string, unknown>>;
  validation: Record<string, unknown>;
  error: string | null;
  started_at: string;
  finished_at: string | null;
  duration_ms: number | null;
}

export interface AdminWorkflowNode {
  id: string;
  execution_id: string | null;
  step: string;
  agent_name: string;
  status: "pending" | "running" | "completed" | "failed" | "skipped" | string;
  seq: number;
  input_data: Record<string, unknown>;
  output_data: Record<string, unknown>;
  intermediate_results: Record<string, unknown>;
  sources: Array<Record<string, unknown>>;
  validation: Record<string, unknown>;
  error: string | null;
  started_at: string | null;
  finished_at: string | null;
  duration_ms: number | null;
}

export interface AdminWorkflowEdge {
  id: string;
  source: string;
  target: string;
  label: string;
  status: string;
}

export interface AdminRunSummary {
  id: string;
  research_id: string;
  task: string;
  status: string;
  params?: Record<string, unknown>;
  stats: Record<string, unknown>;
  error: string | null;
  started_at: string;
  finished_at: string | null;
}

export interface AdminWorkflowData {
  run: AdminRunSummary;
  active_node_id: string | null;
  nodes: AdminWorkflowNode[];
  edges: AdminWorkflowEdge[];
  executions: AdminExecutionRecord[];
  events: Array<{
    id: number;
    type: string;
    agent: string | null;
    message: string;
    data: Record<string, unknown>;
    created_at: string;
  }>;
}

export interface AdminSessionListItem {
  id: string;
  title: string;
  category: string | null;
  brief_confirmed: boolean;
  brief_revision: number;
  candidate_counts: Record<string, number>;
  total_candidates: number;
  failed_executions: number;
  latest_run: {
    id: string;
    task: string;
    status: string;
    started_at: string;
    finished_at: string | null;
  } | null;
  created_at: string;
  updated_at: string;
}

export interface AdminOverviewData {
  counts: {
    sessions: number;
    runs_total: number;
    runs_running: number;
    runs_failed: number;
    pending_candidates: number;
    failed_executions: number;
    sources_total?: number;
    sources_enabled?: number;
    sources_blocked?: number;
  };
  recent_failures: AdminExecutionRecord[];
  recent_runs: AdminRunSummary[];
}

export interface AdminAdapterMeta {
  key: string;
  name: string;
  description: string;
  access_method: "structured_html" | "official_api" | string;
  supports_categories: string[];
  supports_keyword_search: boolean;
  requires_credentials: boolean;
  default_config: Record<string, unknown>;
}

export interface AdminSource {
  id: string;
  key: string;
  name: string;
  base_url: string;
  adapter: string;
  enabled: boolean;
  categories: string[];
  config: Record<string, unknown>;
  notes: string;
  is_default: boolean;
  status: string;
  status_detail?: string | null;
  credentials_configured: boolean;
  in_cooldown: boolean;
  blocked_until?: string | null;
  last_success_at?: string | null;
  last_attempt_at?: string | null;
  last_error?: string | null;
  consecutive_failures: number;
  last_test_at?: string | null;
  last_test_ok?: boolean | null;
  last_test_report?: Record<string, unknown>;
  adapter_meta?: AdminAdapterMeta | null;
}

export interface AdminSourceRun {
  id: string;
  source_id: string;
  research_id: string | null;
  run_id: string | null;
  purpose: string;
  status: string;
  method: string | null;
  requests_made: number;
  listings_found: number;
  products_extracted: number;
  error: string | null;
  detail: Record<string, unknown>;
  started_at: string;
  finished_at: string | null;
}

export interface AdminSourceListResponse {
  sources: AdminSource[];
  adapters: AdminAdapterMeta[];
}

export interface AdminSourceTestResult {
  source: AdminSource;
  report: {
    ok: boolean;
    status: string;
    robots_allowed?: boolean;
    http_status?: number;
    listings_found?: number;
    sample_products?: Array<{ name: string; brand?: string | null; price?: number | null; url: string; specs_count?: number }>;
    error?: string | null;
  };
}

export interface AdminSessionDetail {
  session: {
    id: string;
    title: string;
    category: string | null;
    brief_confirmed: boolean;
    brief_revision: number;
    created_at: string;
    updated_at: string;
  };
  brief: Record<string, unknown>;
  candidates: Array<{ id: string; name: string; state: string; discovered_via: string }>;
  runs: AdminRunSummary[];
  executions: AdminExecutionRecord[];
  decision_trace: Array<Record<string, unknown>>;
}

export const adminApi = {
  me: () => apiRequest<{ authenticated: boolean; username: string }>("/api/v1/admin/auth/me"),
  login: (body: { token?: string; username?: string; password?: string }) =>
    apiRequest<{ authenticated: boolean; username: string }>("/api/v1/admin/auth/login", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  logout: () => apiRequest<{ authenticated: boolean }>("/api/v1/admin/auth/logout", { method: "POST" }),
  overview: () => apiRequest<AdminOverviewData>("/api/v1/admin/overview"),
  sessions: () => apiRequest<AdminSessionListItem[]>("/api/v1/admin/sessions"),
  sessionDetail: (sid: string) => apiRequest<AdminSessionDetail>(`/api/v1/admin/sessions/${sid}`),
  runWorkflow: (runId: string) => apiRequest<AdminWorkflowData>(`/api/v1/admin/runs/${runId}/workflow`),
  listSources: () => apiRequest<AdminSourceListResponse>("/api/v1/admin/sources"),
  createSource: (body: {
    key: string;
    name: string;
    base_url: string;
    adapter: string;
    enabled: boolean;
    categories: string[];
    config: Record<string, unknown>;
    notes: string;
  }) => apiRequest<AdminSource>("/api/v1/admin/sources", { method: "POST", body: JSON.stringify(body) }),
  updateSource: (
    sourceId: string,
    body: {
      name?: string;
      base_url?: string;
      adapter?: string;
      enabled?: boolean;
      categories?: string[];
      config?: Record<string, unknown>;
      notes?: string;
      clear_cooldown?: boolean;
    },
  ) => apiRequest<AdminSource>(`/api/v1/admin/sources/${sourceId}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteSource: (sourceId: string) =>
    apiRequest<{ deleted: boolean }>(`/api/v1/admin/sources/${sourceId}`, { method: "DELETE" }),
  testSource: (sourceId: string, body: { category?: string; query?: string } = {}) =>
    apiRequest<AdminSourceTestResult>(`/api/v1/admin/sources/${sourceId}/test`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  sourceRuns: (sourceId: string) => apiRequest<AdminSourceRun[]>(`/api/v1/admin/sources/${sourceId}/runs`),
};

export function streamAdminRun(
  runId: string,
  onEvent: () => void,
  onDone: () => void,
): () => void {
  const es = new EventSource(`/api/v1/admin/runs/${encodeURIComponent(runId)}/stream`, {
    withCredentials: true,
  });
  const handle = (e: MessageEvent) => {
    onEvent();
    try {
      const parsed = JSON.parse(e.data) as { type?: string };
      if (parsed.type === "run_finished") {
        es.close();
        onDone();
      }
    } catch {
      // ignore
    }
  };
  for (const t of ["run_started", "agent_started", "agent_finished", "progress", "warning", "error", "run_finished"]) {
    es.addEventListener(t, handle as EventListener);
  }
  es.onerror = () => {
    es.close();
    onDone();
  };
  return () => es.close();
}
