export type CandidateState = "active" | "pending" | "eliminated" | "shortlisted";
export type RequirementKind = "hard" | "preference";
export type Operator = "lte" | "gte" | "lt" | "gt" | "eq" | "neq" | "includes" | "one_of" | "is_true";

export interface Requirement {
  id: string;
  attribute: string;
  label: string;
  kind: RequirementKind;
  operator: Operator;
  value: unknown;
  unit?: string | null;
  rationale: string;
  quote?: string | null;
  source: string;
  description: string;
}

export interface UnresolvedSlot {
  slot: string;
  question: string;
  importance: number;
}

export interface Brief {
  research_id: string;
  revision: number;
  confirmed: boolean;
  confirmed_revision?: number | null;
  confirmed_at?: string | null;
  category?: string | null;
  usage: string[];
  budget?: {
    max: number;
    currency: string;
    kind: RequirementKind;
    requirement_id: string;
  } | null;
  hard_constraints: Requirement[];
  preferences: Requirement[];
  unresolved: UnresolvedSlot[];
  notes: string[];
}

export interface SessionSummary {
  id: string;
  title: string;
  category?: string | null;
  brief_confirmed: boolean;
  brief_revision: number;
  candidate_count: number;
  created_at: string;
  updated_at: string;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant" | string;
  content: string;
  meta: {
    questions?: QuestionHint[];
    ready_to_confirm?: boolean;
  };
  created_at: string;
}

export interface QuestionHint {
  key: string;
  question: string;
}

export interface ChatResponse {
  reply: string;
  questions: QuestionHint[];
  ready_to_confirm: boolean;
  brief: Brief;
}

export interface EvidenceItem {
  id: string;
  candidate_id: string;
  kind: string;
  key: string;
  value: unknown;
  unit?: string | null;
  source_type: string;
  source_url?: string | null;
  source_name?: string | null;
  passage?: string | null;
  confidence: number;
  retrieved_at: string;
  time_sensitive: boolean;
  stale: boolean;
  freshness: "current" | "historical" | "n/a";
}

export interface DecisionEvent {
  id: string;
  seq: number;
  candidate_id: string;
  kind: string;
  actor: string;
  from_state: string | null;
  to_state: string;
  reason: string;
  requirement_ids: string[];
  evidence_ids: string[];
  brief_revision: number;
  reverses_event_id: string | null;
  suggestion_id: string | null;
  reversed: boolean;
  created_at: string;
}

export interface CandidateOffer {
  price: number;
  currency: string;
  seller?: string | null;
  url?: string | null;
  source_name?: string | null;
  retrieved_at: string;
  stale: boolean;
}

export interface CandidateSourceLink {
  label: string;
  url: string;
}

export interface PriceSummary {
  value: number;
  currency: string;
  status: string;
  checked_at?: string | null;
  stale: boolean;
  seller?: string | null;
  offer_url?: string | null;
  note: string;
}

export interface SpecEntry {
  status: string;
  value: unknown;
  values: unknown[];
  evidence_ids: string[];
  checked_at?: string | null;
}

export interface CandidateCheck {
  requirement_id: string;
  attribute: string;
  label: string;
  kind: RequirementKind;
  verdict: string;
  observed: unknown[];
  evidence_ids: string[];
  detail: string;
}

export interface UnresolvedRequirementDetail {
  requirement_id: string;
  attribute: string;
  label: string;
  issue_type: "unknown" | "conflicting" | "stale" | string;
  detail: string;
  observed_values: unknown[];
  evidence: EvidenceItem[];
  can_resolve_via_research: boolean;
  recommended_action: string;
}

export interface PendingDetails {
  summary: string;
  can_resolve_via_research: boolean;
  unresolved_requirements: UnresolvedRequirementDetail[];
}

export interface Candidate {
  id: string;
  name: string;
  brand?: string | null;
  model?: string | null;
  state: CandidateState;
  product_url?: string | null;
  image_url?: string | null;
  discovered_via?: string;
  state_reason: string;
  last_event_id?: string | null;
  reversible_event_id?: string | null;
  price?: PriceSummary | null;
  offers?: CandidateOffer[];
  sources?: CandidateSourceLink[];
  specs: Record<string, SpecEntry>;
  checks?: CandidateCheck[];
  preference_score?: { satisfied: number; violated: number; unknown: number; total: number };
  pending_suggestion_id?: string | null;
  pending_details?: PendingDetails | null;
  history?: DecisionEvent[];
}

export interface ResultsGrouped {
  shortlist: Candidate[];
  pending: Candidate[];
  eliminated: Candidate[];
}

export interface Suggestion {
  id: string;
  candidate_id: string;
  requirement_ids: string[];
  evidence_ids: string[];
  rationale: string;
  status: "proposed" | "approved" | "rejected" | string;
  created_at: string;
}

export interface BlockerReport {
  candidates_total: number;
  suitable_candidates: number;
  exhausted: boolean;
  blockers: Array<{
    requirement_id: string;
    label: string;
    kind: string;
    eliminated_candidates: number;
  }>;
  options: string[];
  message: string;
}

export interface MapNode {
  id: string;
  type: "brief" | "requirement" | "candidate" | "decision" | "evidence";
  label: string;
  state: string;
  data: Record<string, unknown>;
}

export interface MapEdge {
  id: string;
  source: string;
  target: string;
  relation: "defines" | "considers" | "decided" | "based_on" | "supported_by" | "reverses";
}

export interface DecisionMapData {
  version: number;
  research_id: string;
  brief_revision: number;
  generated_at: string;
  nodes: MapNode[];
  edges: MapEdge[];
}

export interface ResearchRun {
  id: string;
  research_id: string;
  task: string;
  status: string;
  summary: Record<string, unknown>;
  started_at: string;
  finished_at?: string | null;
}

export interface UserRunProgressEvent {
  id: number;
  run_id: string;
  type: string;
  message: string;
  status?: string;
  created_at: string;
}

export interface RestoreSnapshot {
  research: { id: string; title: string; category?: string | null; created_at: string; updated_at: string };
  brief: Brief;
  candidates: Candidate[];
  results_grouped: ResultsGrouped;
  decision_history: DecisionEvent[];
  suggestions: Suggestion[];
  decision_map: DecisionMapData;
  evidence: EvidenceItem[];
  messages: ChatMessage[];
  blockers: BlockerReport;
  latest_run?: ResearchRun | null;
  needs_price_refresh: string[];
  notice: string;
}

export interface LLMProviderInfo {
  id: string;
  name: string;
  example_model: string;
}

export interface LLMStatus {
  connected: boolean;
  mode?: "local" | "cloud" | null;
  provider?: string | null;
  model?: string | null;
  base_url?: string | null;
  has_api_key: boolean;
  capabilities: Record<string, unknown>;
  warnings: string[];
  session_expires_in_seconds?: number | null;
}
