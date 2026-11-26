"use client";

import "@xyflow/react/dist/style.css";

import { Background, Handle, MarkerType, Position, ReactFlow, type Edge, type Node, type NodeProps, useNodesState } from "@xyflow/react";
import { BookOpenText, ClipboardList, PenLine, ShieldCheck, UserCheck } from "lucide-react";
import { useTheme } from "next-themes";
import { memo, useEffect, useMemo } from "react";

import type { AgentNode, NodeState } from "@/lib/run-state";
import { cn } from "@/lib/utils";

type AgentNodeData = { label: string; description: string; state: NodeState; visits: number; agent: AgentNode };
type AgentFlowNode = Node<AgentNodeData, "agent">;

const META: Record<AgentNode, { label: string; description: string; icon: React.ElementType; x: number; y: number }> = {
  planner: { label: "Planner", description: "Breaks the question down", icon: ClipboardList, x: 0, y: 80 },
  human_review: { label: "Human review", description: "Approve / edit the plan", icon: UserCheck, x: 220, y: 80 },
  researcher: { label: "Researcher", description: "Searches & reads sources", icon: BookOpenText, x: 440, y: 80 },
  critic: { label: "Critic", description: "Checks claims & gaps", icon: ShieldCheck, x: 660, y: 0 },
  writer: { label: "Writer", description: "Writes the cited report", icon: PenLine, x: 660, y: 170 },
};

const STATE_STYLE: Record<NodeState, string> = {
  idle: "border-border bg-card text-muted-foreground",
  active: "border-indigo-500 bg-indigo-50 text-indigo-900 ring-4 ring-indigo-500/25 dark:bg-indigo-950 dark:text-indigo-100",
  waiting: "border-amber-500 bg-amber-50 text-amber-900 ring-4 ring-amber-500/25 dark:bg-amber-950 dark:text-amber-100",
  done: "border-emerald-500/60 bg-emerald-50 text-emerald-900 dark:bg-emerald-950/60 dark:text-emerald-100",
  error: "border-red-500 bg-red-50 text-red-900 dark:bg-red-950 dark:text-red-100",
};

const STATE_LABEL: Record<NodeState, string> = {
  idle: "idle",
  active: "running",
  waiting: "waiting for you",
  done: "done",
  error: "error",
};

const AgentNodeView = memo(function AgentNodeView({ data }: NodeProps<AgentFlowNode>) {
  const Icon = META[data.agent].icon;
  return (
    <div
      className={cn("w-44 rounded-xl border-2 px-3 py-2 shadow-sm transition-all duration-300", STATE_STYLE[data.state])}
      data-testid={`agent-node-${data.agent}`}
      data-state={data.state}
      aria-label={`${data.label}: ${STATE_LABEL[data.state]}`}
    >
      <Handle type="target" position={Position.Left} className="!opacity-0" />
      <div className="flex items-center gap-2">
        <span className={cn("relative flex size-7 items-center justify-center rounded-lg bg-background/70")}>
          <Icon className="size-4" aria-hidden />
          {data.state === "active" && (
            <span className="absolute -right-0.5 -top-0.5 size-2.5 animate-ping rounded-full bg-indigo-500" />
          )}
        </span>
        <div className="min-w-0">
          <div className="text-sm font-semibold leading-tight">{data.label}</div>
          <div className="truncate text-[11px] opacity-80">{data.description}</div>
        </div>
      </div>
      <div className="mt-1.5 flex justify-between text-[10px] uppercase tracking-wide opacity-80">
        <span>{STATE_LABEL[data.state]}</span>
        {data.visits > 0 && <span>×{data.visits}</span>}
      </div>
      <Handle type="source" position={Position.Right} className="!opacity-0" />
      <Handle id="top" type="source" position={Position.Top} className="!opacity-0" />
      <Handle id="bottom" type="target" position={Position.Bottom} className="!opacity-0" />
    </div>
  );
});

const nodeTypes = { agent: AgentNodeView };

export function AgentGraph({
  nodeStates,
  visits,
  activeNode,
}: {
  nodeStates: Record<AgentNode, NodeState>;
  visits: Record<AgentNode, number>;
  activeNode: AgentNode | null;
}) {
  const { resolvedTheme } = useTheme();
  // Keep React Flow's own node state (it stores measured dimensions there) and only patch
  // `data` on updates; replacing node objects would hide them until they are re-measured.
  const [nodes, setNodes, onNodesChange] = useNodesState<AgentFlowNode>(
    (Object.keys(META) as AgentNode[]).map((agent) => ({
      id: agent,
      type: "agent",
      position: { x: META[agent].x, y: META[agent].y },
      draggable: false,
      data: { agent, label: META[agent].label, description: META[agent].description, state: nodeStates[agent], visits: visits[agent] },
    })),
  );

  useEffect(() => {
    setNodes((current) =>
      current.map((node) => {
        const agent = node.id as AgentNode;
        if (node.data.state === nodeStates[agent] && node.data.visits === visits[agent]) return node;
        return { ...node, data: { ...node.data, state: nodeStates[agent], visits: visits[agent] } };
      }),
    );
  }, [nodeStates, visits, setNodes]);

  const edges: Edge[] = useMemo(() => {
    const mk = (source: AgentNode, target: AgentNode, label?: string, extra: Partial<Edge> = {}): Edge => ({
      id: `${source}-${target}`,
      source,
      target,
      label,
      animated: activeNode === source || activeNode === target,
      markerEnd: { type: MarkerType.ArrowClosed },
      style: { strokeWidth: activeNode === source ? 2.5 : 1.5 },
      labelStyle: { fontSize: 10 },
      ...extra,
    });
    return [
      mk("planner", "human_review"),
      mk("human_review", "researcher"),
      mk("researcher", "critic"),
      mk("critic", "researcher", "gaps → research more", { type: "smoothstep", style: { strokeDasharray: "4 3" } }),
      mk("critic", "writer", "sufficient"),
      mk("researcher", "writer", "stop / budget", { style: { strokeDasharray: "2 4", opacity: 0.6 } }),
      mk("researcher", "planner", undefined, {
        type: "smoothstep",
        sourceHandle: "top",
        targetHandle: "bottom",
        style: { strokeDasharray: "2 4", opacity: 0.6 },
      }),
    ];
  }, [activeNode]);

  return (
    <div className="h-72 w-full overflow-hidden rounded-xl border bg-muted/30" role="img" aria-label="Agent graph">
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        onNodesChange={onNodesChange}
        fitView
        fitViewOptions={{ padding: 0.15 }}
        nodesDraggable={false}
        nodesConnectable={false}
        elementsSelectable={false}
        zoomOnScroll={false}
        panOnDrag={false}
        proOptions={{ hideAttribution: true }}
        forceColorMode={resolvedTheme === "dark" ? "dark" : "light"}
      >
        <Background gap={18} size={1} />
      </ReactFlow>
    </div>
  );
}
