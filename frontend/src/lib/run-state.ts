import GithubSlugger from "github-slugger";

import type { RunEvent, RunStatus } from "./types";

export const AGENT_NODES = ["planner", "human_review", "researcher", "critic", "writer"] as const;
export type AgentNode = (typeof AGENT_NODES)[number];
export type NodeState = "idle" | "active" | "waiting" | "done" | "error";

export interface DerivedRunState {
  nodeStates: Record<AgentNode, NodeState>;
  activeNode: AgentNode | null;
  visits: Record<AgentNode, number>;
  status: RunStatus | null;
  budgetUsed: number;
  budgetLimit: number;
  lastSeq: number;
}

const isNode = (agent: string | null): agent is AgentNode =>
  !!agent && (AGENT_NODES as readonly string[]).includes(agent);

/** Fold the event stream into per-node visual state for the live agent graph. */
export function deriveRunState(events: RunEvent[], initialStatus: RunStatus | null = null): DerivedRunState {
  const nodeStates = Object.fromEntries(AGENT_NODES.map((n) => [n, "idle"])) as Record<AgentNode, NodeState>;
  const visits = Object.fromEntries(AGENT_NODES.map((n) => [n, 0])) as Record<AgentNode, number>;
  let activeNode: AgentNode | null = null;
  let status = initialStatus;
  let budgetUsed = 0;
  let budgetLimit = 0;
  let lastSeq = 0;
  for (const ev of events) {
    lastSeq = Math.max(lastSeq, ev.seq);
    if (ev.type === "run_status" && typeof ev.data.status === "string") status = ev.data.status as RunStatus;
    if (ev.type === "llm_call") {
      budgetUsed = Number(ev.data.budget_used ?? budgetUsed);
      budgetLimit = Number(ev.data.budget_limit ?? budgetLimit);
    }
    if (!isNode(ev.agent)) continue;
    if (ev.type === "node_start") {
      if (activeNode && activeNode !== ev.agent && nodeStates[activeNode] === "active") nodeStates[activeNode] = "done";
      nodeStates[ev.agent] = "active";
      visits[ev.agent] += 1;
      activeNode = ev.agent;
    } else if (ev.type === "node_end") {
      nodeStates[ev.agent] = "done";
      if (activeNode === ev.agent) activeNode = null;
    } else if (ev.type === "node_waiting") {
      nodeStates[ev.agent] = "waiting";
      activeNode = ev.agent;
    } else if (ev.type === "error") {
      nodeStates[ev.agent] = "error";
    }
  }
  if (status && ["completed", "failed", "cancelled"].includes(status)) {
    activeNode = null;
    for (const n of AGENT_NODES) if (nodeStates[n] === "active") nodeStates[n] = status === "failed" ? "error" : "done";
  }
  return { nodeStates, activeNode, visits, status, budgetUsed, budgetLimit, lastSeq };
}

/** Merge new events into an ordered, de-duplicated list. */
export function mergeEvents(current: RunEvent[], incoming: RunEvent[]): RunEvent[] {
  if (incoming.length === 0) return current;
  const bySeq = new Map(current.map((e) => [e.seq, e]));
  for (const e of incoming) bySeq.set(e.seq, e);
  return [...bySeq.values()].sort((a, b) => a.seq - b.seq);
}

export interface TocEntry {
  id: string;
  text: string;
  level: number;
}

/** Build a table of contents from markdown headings (## and ###), matching rehype-slug ids. */
export function buildToc(markdown: string): TocEntry[] {
  const slugger = new GithubSlugger();
  const entries: TocEntry[] = [];
  for (const line of markdown.split("\n")) {
    const m = /^(#{1,3})\s+(.+?)\s*$/.exec(line);
    if (!m) continue;
    const id = slugger.slug(m[2]);
    if (m[1].length >= 2) entries.push({ id, text: m[2], level: m[1].length });
  }
  return entries;
}

/** Turn inline numeric citations like [3] into links to the source list anchors. */
export function linkCitations(markdown: string): string {
  const [body, ...rest] = markdown.split(/\n## Sources\n/);
  const linked = body.replace(/\[(\d{1,3})\](?!\(|:)/g, (_m, n: string) => `[\\[${n}\\]](#source-${n})`);
  return rest.length ? `${linked}\n## Sources\n${rest.join("\n## Sources\n")}` : linked;
}
