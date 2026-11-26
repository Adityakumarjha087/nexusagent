import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { EventTimeline } from "@/components/app/event-timeline";
import { BudgetBar, MetricsPanel } from "@/components/app/metrics-panel";
import { NewRunForm } from "@/components/app/new-run-form";
import { PlanReview } from "@/components/app/plan-review";
import { ReportView } from "@/components/app/report-view";
import { RunList } from "@/components/app/run-list";
import { EmptyState, ErrorState } from "@/components/app/states";
import { StatusBadge } from "@/components/app/status-badge";
import { ev, RUN } from "@/test/fixtures";

describe("NewRunForm", () => {
  it("validates the question before submitting", async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined);
    render(<NewRunForm onSubmit={onSubmit} />);
    await userEvent.type(screen.getByLabelText("Research question"), "short");
    await userEvent.click(screen.getByRole("button", { name: /start research/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/at least 10 characters/);
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it("submits depth, budget and auto-approve", async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined);
    render(<NewRunForm onSubmit={onSubmit} />);
    await userEvent.click(screen.getByRole("button", { name: /solid-state batteries/i }));
    await userEvent.click(screen.getByText("Deep"));
    await userEvent.click(screen.getByRole("switch"));
    await userEvent.click(screen.getByRole("button", { name: /start research/i }));
    await waitFor(() =>
      expect(onSubmit).toHaveBeenCalledWith({
        question: "What is the current state of solid-state batteries for electric vehicles?",
        depth: "deep",
        token_budget: 60000,
        auto_approve: true,
      }),
    );
  });

  it("shows server errors", async () => {
    render(<NewRunForm onSubmit={vi.fn().mockRejectedValue(new Error("Rate limit exceeded"))} />);
    await userEvent.type(screen.getByLabelText("Research question"), "A sufficiently long question?");
    await userEvent.click(screen.getByRole("button", { name: /start research/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Rate limit exceeded");
  });
});

describe("PlanReview", () => {
  const plan = [
    { id: "q1", question: "What is X?", rationale: "" },
    { id: "q2", question: "What are the risks of X?", rationale: "" },
  ];

  it("approves the unedited plan without sending it", async () => {
    const onApprove = vi.fn().mockResolvedValue(undefined);
    render(<PlanReview plan={plan} onApprove={onApprove} />);
    await userEvent.click(screen.getByRole("button", { name: "Approve plan" }));
    expect(onApprove).toHaveBeenCalledWith(undefined);
  });

  it("sends an edited, reordered plan", async () => {
    const onApprove = vi.fn().mockResolvedValue(undefined);
    render(<PlanReview plan={plan} onApprove={onApprove} />);
    const first = screen.getByLabelText("Sub-question 1");
    await userEvent.clear(first);
    await userEvent.type(first, "What is the history of X?");
    await userEvent.click(screen.getAllByRole("button", { name: "Move down" })[0]);
    await userEvent.click(screen.getByRole("button", { name: "Approve edited plan" }));
    expect(onApprove).toHaveBeenCalledWith([
      { id: "q2", question: "What are the risks of X?", rationale: "" },
      { id: "q1", question: "What is the history of X?", rationale: "" },
    ]);
  });

  it("requires at least one sub-question", async () => {
    render(<PlanReview plan={plan} onApprove={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: "Remove sub-question 1" }));
    await userEvent.click(screen.getByRole("button", { name: "Remove sub-question 1" }));
    await userEvent.click(screen.getByRole("button", { name: "Approve edited plan" }));
    expect(screen.getByRole("alert")).toHaveTextContent(/at least one/);
  });

  it("is read-only for viewers", () => {
    render(<PlanReview plan={plan} onApprove={vi.fn()} readOnly />);
    expect(screen.queryByRole("button", { name: /approve/i })).not.toBeInTheDocument();
    expect(screen.getByLabelText("Sub-question 1")).toBeDisabled();
  });
});

describe("EventTimeline", () => {
  it("renders events and filters by category", async () => {
    render(
      <EventTimeline
        events={[
          ev("thought", "planner", {}, "Breaking the question down"),
          ev("tool_call", "researcher", {}, "web_search(solid-state)"),
          ev("node_end", "planner", {}, "hidden by default"),
        ]}
      />,
    );
    expect(screen.getByText("Breaking the question down")).toBeInTheDocument();
    expect(screen.queryByText("hidden by default")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("tab", { name: "Tool calls" }));
    expect(screen.queryByText("Breaking the question down")).not.toBeInTheDocument();
    expect(screen.getByText("web_search(solid-state)")).toBeInTheDocument();
  });

  it("shows an empty state", () => {
    render(<EventTimeline events={[]} />);
    expect(screen.getByText(/waiting for agent activity/i)).toBeInTheDocument();
  });
});

describe("ReportView", () => {
  it("renders TOC, linked citations and the sources list", () => {
    const md = "# Report\n\n## Executive Summary\n\nBatteries are safer [1].\n\n## Risks\n\nDendrites [2].\n\n## Sources\n\n1. x\n";
    render(
      <ReportView
        markdown={md}
        sources={[
          { id: 1, url: "https://a.example/one", title: "Source One", snippet: "s1" },
          { id: 2, url: "https://b.example/two", title: "Source Two", snippet: "", published: "2026-01-01" },
        ]}
      />,
    );
    const toc = screen.getByTestId("report-toc");
    expect(toc).toHaveTextContent("Executive Summary");
    expect(toc).toHaveTextContent("Sources (2)");
    expect(screen.getByRole("link", { name: "Citation 1" })).toHaveAttribute("href", "#source-1");
    expect(screen.getByRole("link", { name: "Source Two" })).toHaveAttribute("href", "https://b.example/two");
    expect(document.getElementById("source-2")).toHaveTextContent("b.example · 2026-01-01");
    expect(document.getElementById("executive-summary")).not.toBeNull();
  });
});

describe("misc components", () => {
  it("renders run rows with actions", async () => {
    const onRerun = vi.fn();
    const onFork = vi.fn();
    render(<RunList runs={[{ ...RUN, parent_kind: "fork", budget_exhausted: true }]} onRerun={onRerun} onFork={onFork} />);
    expect(screen.getByRole("link", { name: RUN.title })).toHaveAttribute("href", "/runs/run1/report");
    expect(screen.getByText("Forked")).toBeInTheDocument();
    expect(screen.getByText("Budget hit")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /re-run/i }));
    fireEvent.click(screen.getByRole("button", { name: /fork/i }));
    expect(onRerun).toHaveBeenCalledWith(expect.objectContaining({ id: "run1" }));
    expect(onFork).toHaveBeenCalled();
  });

  it("renders status badges, budget bar and metrics", () => {
    render(<StatusBadge status="awaiting_approval" />);
    expect(screen.getByTestId("status-badge")).toHaveTextContent("Awaiting approval");
    render(<BudgetBar used={45000} limit={60000} />);
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "75");
    render(
      <MetricsPanel
        metrics={{
          run_id: "r",
          token_budget: 60000,
          total_tokens: 15000,
          cost_usd: 0.02,
          latency_ms: 9000,
          budget_exhausted: false,
          agents: [
            { agent: "researcher", llm_calls: 9, tool_calls: 12, input_tokens: 10000, output_tokens: 2000, cost_usd: 0.015, llm_latency_ms: 100, tool_latency_ms: 300, node_latency_ms: 8000, failures: 0 },
          ],
        }}
      />,
    );
    expect(screen.getByRole("table", { name: "Per-agent metrics" })).toHaveTextContent("researcher");
    expect(screen.getByText("$0.02")).toBeInTheDocument();
  });

  it("renders empty and error states", async () => {
    const retry = vi.fn();
    render(<EmptyState title="Nothing here" description="desc" />);
    render(<ErrorState message="Boom" onRetry={retry} />);
    expect(screen.getByText("Nothing here")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(retry).toHaveBeenCalled();
  });
});

describe("security & i18n rendering", () => {
  it("never renders raw HTML from reports (XSS)", () => {
    const md =
      "# Report\n\n## Findings\n\nClaim <script>window.__pwned = true</script> [1]. <img src=x onerror=\"window.__pwned=true\"> [javascript link](javascript:alert(1))\n";
    const { container } = render(
      <ReportView markdown={md} sources={[{ id: 1, url: "https://a.example/x", title: "A", snippet: "" }]} />,
    );
    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("img")).toBeNull();
    const link = screen.getByText("javascript link").closest("a");
    expect(link?.getAttribute("href") ?? "").not.toMatch(/^javascript:/);
    expect((window as unknown as { __pwned?: boolean }).__pwned).toBeUndefined();
  });

  it("renders unicode, emoji and RTL text in reports and run lists", () => {
    render(
      <ReportView
        markdown={"# تقرير 🔋\n\n## 固态电池\n\nمرحبا بالعالم [1].\n"}
        sources={[{ id: 1, url: "https://a.example/x", title: "مصدر 🌍", snippet: "" }]}
      />,
    );
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("تقرير 🔋");
    expect(screen.getByTestId("report-toc")).toHaveTextContent("固态电池");
    expect(screen.getByRole("link", { name: "مصدر 🌍" })).toBeInTheDocument();
  });

  it("rejects whitespace-only questions", async () => {
    const onSubmit = vi.fn();
    render(<NewRunForm onSubmit={onSubmit} />);
    await userEvent.type(screen.getByLabelText("Research question"), "            ");
    await userEvent.click(screen.getByRole("button", { name: /start research/i }));
    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it("prevents double submission while a run is being created", async () => {
    let resolve: () => void = () => undefined;
    const onSubmit = vi.fn(() => new Promise<void>((r) => (resolve = r)));
    render(<NewRunForm onSubmit={onSubmit} />);
    await userEvent.type(screen.getByLabelText("Research question"), "A sufficiently long question?");
    const button = screen.getByRole("button", { name: /start research/i });
    await userEvent.click(button);
    expect(button).toBeDisabled();
    await userEvent.click(button);
    expect(onSubmit).toHaveBeenCalledTimes(1);
    resolve();
    await waitFor(() => expect(button).not.toBeDisabled());
  });
});
