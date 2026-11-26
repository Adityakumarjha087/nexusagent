import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { AgentGraph } from "@/components/app/agent-graph";

vi.mock("next-themes", () => ({ useTheme: () => ({ resolvedTheme: "light" }) }));

describe("AgentGraph", () => {
  it("renders every agent node with its live state", async () => {
    render(
      <div style={{ width: 900, height: 300 }}>
        <AgentGraph
          nodeStates={{ planner: "done", human_review: "done", researcher: "active", critic: "idle", writer: "idle" }}
          visits={{ planner: 1, human_review: 1, researcher: 2, critic: 1, writer: 0 }}
          activeNode="researcher"
        />
      </div>,
    );
    const researcher = await screen.findByTestId("agent-node-researcher");
    expect(researcher).toHaveAttribute("data-state", "active");
    expect(researcher).toHaveTextContent("×2");
    expect(screen.getByTestId("agent-node-writer")).toHaveAttribute("data-state", "idle");
    expect(screen.getByLabelText("Planner: done")).toBeInTheDocument();
  });
});
