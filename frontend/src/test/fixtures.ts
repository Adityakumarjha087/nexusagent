import type { RunEvent, RunSummary } from "@/lib/types";

let seq = 0;
export function ev(type: string, agent: string | null = null, data: Record<string, unknown> = {}, message = ""): RunEvent {
  seq += 1;
  return { seq, type, agent, message: message || type, data, created_at: new Date().toISOString() };
}

export function resetSeq() {
  seq = 0;
}

export const RUN: RunSummary = {
  id: "run1",
  owner_id: "u1",
  title: "Solid-state batteries",
  question: "What is the current state of solid-state batteries?",
  depth: "standard",
  status: "completed",
  auto_approve: false,
  token_budget: 60000,
  tokens_input: 12000,
  tokens_output: 3000,
  cost_usd: 0.024,
  latency_ms: 13500,
  budget_exhausted: false,
  stopped_early: false,
  parent_id: null,
  parent_kind: null,
  llm_provider: "fake",
  llm_model: "nexus-fake-1",
  created_at: new Date().toISOString(),
  started_at: null,
  completed_at: null,
};
