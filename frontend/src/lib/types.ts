export type Role = "admin" | "researcher" | "viewer";
export type Depth = "quick" | "standard" | "deep";
export type RunStatus =
  | "queued"
  | "planning"
  | "awaiting_approval"
  | "running"
  | "completed"
  | "failed"
  | "cancelled";

export interface User {
  id: string;
  email: string;
  full_name: string;
  role: Role;
  is_active: boolean;
  created_at: string;
}

export interface TokenPair {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
}

export interface AuthResponse extends TokenPair {
  user: User;
}

export interface PlanItem {
  id: string;
  question: string;
  rationale: string;
  status?: string;
  queries?: string[];
}

export interface Source {
  id: number;
  source_id?: number;
  url: string;
  title: string;
  snippet: string;
  published?: string | null;
}

export interface RunSummary {
  id: string;
  owner_id: string;
  title: string;
  question: string;
  depth: Depth;
  status: RunStatus;
  auto_approve: boolean;
  token_budget: number;
  tokens_input: number;
  tokens_output: number;
  cost_usd: number;
  latency_ms: number;
  budget_exhausted: boolean;
  stopped_early: boolean;
  parent_id: string | null;
  parent_kind: "rerun" | "fork" | null;
  llm_provider: string;
  llm_model: string;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
}

export interface RunDetail extends RunSummary {
  plan: PlanItem[];
  sources: Source[];
  critique: Record<string, unknown>;
  guidance: string[];
  report_md: string | null;
  error: string | null;
  trace_url: string | null;
}

export interface RunPage {
  items: RunSummary[];
  total: number;
  page: number;
  page_size: number;
}

export interface RunEvent {
  seq: number;
  type: string;
  agent: string | null;
  message: string;
  data: Record<string, unknown>;
  created_at: string;
}

export interface AgentMetrics {
  agent: string;
  llm_calls: number;
  tool_calls: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  llm_latency_ms: number;
  tool_latency_ms: number;
  node_latency_ms: number;
  failures: number;
}

export interface RunMetrics {
  run_id: string;
  token_budget: number;
  total_tokens: number;
  cost_usd: number;
  latency_ms: number;
  budget_exhausted: boolean;
  agents: AgentMetrics[];
}

export const TERMINAL: RunStatus[] = ["completed", "failed", "cancelled"];
export const ACTIVE: RunStatus[] = ["queued", "planning", "running"];
