import { beforeEach, describe, expect, it } from "vitest";

import { ev, resetSeq } from "@/test/fixtures";

import { buildToc, deriveRunState, linkCitations, mergeEvents } from "./run-state";

describe("deriveRunState", () => {
  beforeEach(resetSeq);

  it("tracks the active node, visits and loops", () => {
    const events = [
      ev("run_status", null, { status: "planning" }),
      ev("node_start", "planner"),
      ev("node_end", "planner"),
      ev("node_start", "researcher"),
      ev("llm_call", "researcher", { budget_used: 1200, budget_limit: 60000 }),
      ev("node_end", "researcher"),
      ev("node_start", "critic"),
      ev("node_end", "critic"),
      ev("node_start", "researcher"),
    ];
    const s = deriveRunState(events);
    expect(s.activeNode).toBe("researcher");
    expect(s.nodeStates.researcher).toBe("active");
    expect(s.nodeStates.planner).toBe("done");
    expect(s.nodeStates.writer).toBe("idle");
    expect(s.visits.researcher).toBe(2);
    expect(s.budgetUsed).toBe(1200);
    expect(s.status).toBe("planning");
    expect(s.lastSeq).toBe(9);
  });

  it("marks waiting, error and terminal states", () => {
    const waiting = deriveRunState([ev("node_start", "human_review"), ev("node_waiting", "human_review")]);
    expect(waiting.nodeStates.human_review).toBe("waiting");
    const failed = deriveRunState([ev("node_start", "writer"), ev("error", "writer"), ev("run_status", null, { status: "failed" })]);
    expect(failed.nodeStates.writer).toBe("error");
    expect(failed.activeNode).toBeNull();
    const done = deriveRunState([ev("node_start", "writer"), ev("run_status", null, { status: "completed" })]);
    expect(done.nodeStates.writer).toBe("done");
  });
});

describe("mergeEvents", () => {
  it("dedupes by seq and sorts", () => {
    const a = { seq: 2, type: "x", agent: null, message: "", data: {}, created_at: "" };
    const b = { ...a, seq: 1 };
    expect(mergeEvents([a], [b, a]).map((e) => e.seq)).toEqual([1, 2]);
    expect(mergeEvents([a], [])).toEqual([a]);
  });
});

describe("report helpers", () => {
  const md = "# Title\n\n## Executive Summary\n\nClaim [1]. Other [2][3].\n\n## What is X?\n\nText [1].\n\n## Sources\n\n1. [A](https://a.example)\n";

  it("builds a table of contents with GitHub-style slugs", () => {
    expect(buildToc(md)).toEqual([
      { id: "executive-summary", text: "Executive Summary", level: 2 },
      { id: "what-is-x", text: "What is X?", level: 2 },
      { id: "sources", text: "Sources", level: 2 },
    ]);
  });

  it("links inline citations to source anchors, leaving the sources list alone", () => {
    const linked = linkCitations(md);
    expect(linked).toContain("[\\[1\\]](#source-1)");
    expect(linked).toContain("[\\[2\\]](#source-2)[\\[3\\]](#source-3)");
    expect(linked).toContain("1. [A](https://a.example)");
  });
});
