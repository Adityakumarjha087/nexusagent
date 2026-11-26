"use client";

import {
  AlertTriangle,
  Ban,
  BookOpen,
  Brain,
  CheckCircle2,
  CircleDot,
  Cpu,
  Database,
  Flag,
  ListChecks,
  RefreshCw,
  Search,
  ShieldAlert,
  Wrench,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import { Badge } from "@/components/ui/badge";
import type { RunEvent } from "@/lib/types";
import { cn } from "@/lib/utils";

const ICONS: Record<string, React.ElementType> = {
  thought: Brain,
  tool_call: Wrench,
  tool_result: CheckCircle2,
  tool_retry: RefreshCw,
  tool_blocked: Ban,
  llm_call: Cpu,
  plan: ListChecks,
  plan_approved: CheckCircle2,
  critique: ShieldAlert,
  findings: BookOpen,
  memory: Database,
  report: Flag,
  error: AlertTriangle,
  subquestion_start: Search,
};

const TONE: Record<string, string> = {
  error: "text-red-600 dark:text-red-400",
  tool_blocked: "text-amber-600 dark:text-amber-400",
  tool_retry: "text-amber-600 dark:text-amber-400",
  thought: "text-indigo-600 dark:text-indigo-300",
  report: "text-emerald-600 dark:text-emerald-400",
};

const FILTERS = [
  { id: "all", label: "All" },
  { id: "thoughts", label: "Thoughts", types: ["thought", "plan", "critique", "findings", "report"] },
  { id: "tools", label: "Tool calls", types: ["tool_call", "tool_result", "tool_retry", "tool_blocked", "memory"] },
  { id: "llm", label: "LLM calls", types: ["llm_call"] },
] as const;

const HIDDEN_BY_DEFAULT = new Set(["node_end"]);

export function EventTimeline({ events }: { events: RunEvent[] }) {
  const [filter, setFilter] = useState<(typeof FILTERS)[number]["id"]>("all");
  const [follow, setFollow] = useState(true);
  const scroller = useRef<HTMLDivElement>(null);

  const visible = useMemo(() => {
    const f = FILTERS.find((x) => x.id === filter);
    return events.filter((e) =>
      f && "types" in f ? (f.types as readonly string[]).includes(e.type) : !HIDDEN_BY_DEFAULT.has(e.type),
    );
  }, [events, filter]);

  useEffect(() => {
    if (follow && scroller.current) scroller.current.scrollTop = scroller.current.scrollHeight;
  }, [visible.length, follow]);

  return (
    <section aria-label="Live agent activity" className="flex h-full flex-col rounded-xl border">
      <div className="flex flex-wrap items-center gap-2 border-b p-2">
        <h2 className="px-1 text-sm font-semibold">Activity</h2>
        <div className="flex gap-1" role="tablist" aria-label="Filter events">
          {FILTERS.map((f) => (
            <button
              key={f.id}
              role="tab"
              aria-selected={filter === f.id}
              onClick={() => setFilter(f.id)}
              className={cn(
                "rounded-md px-2 py-1 text-xs text-muted-foreground hover:bg-muted",
                filter === f.id && "bg-muted text-foreground",
              )}
            >
              {f.label}
            </button>
          ))}
        </div>
        <label className="ml-auto flex items-center gap-1 text-xs text-muted-foreground">
          <input type="checkbox" checked={follow} onChange={(e) => setFollow(e.target.checked)} /> Follow
        </label>
      </div>
      <div ref={scroller} className="max-h-[560px] min-h-64 flex-1 overflow-y-auto" aria-live="polite" data-testid="event-timeline">
        {visible.length === 0 ? (
          <p className="p-6 text-center text-sm text-muted-foreground">Waiting for agent activity…</p>
        ) : (
          <ol className="divide-y">
            {visible.map((ev) => {
              const Icon = ICONS[ev.type] ?? CircleDot;
              return (
                <li key={ev.seq} className="flex gap-3 px-3 py-2 text-sm" data-event-type={ev.type}>
                  <Icon className={cn("mt-0.5 size-4 shrink-0 text-muted-foreground", TONE[ev.type])} aria-hidden />
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      {ev.agent && (
                        <Badge variant="secondary" className="h-5 px-1.5 text-[10px] capitalize">
                          {ev.agent.replace("_", " ")}
                        </Badge>
                      )}
                      <span className="text-[10px] uppercase tracking-wide text-muted-foreground">
                        {ev.type.replace(/_/g, " ")}
                      </span>
                      <span className="ml-auto text-[10px] tabular-nums text-muted-foreground">#{ev.seq}</span>
                    </div>
                    <p className={cn("mt-0.5 break-words", ev.type === "thought" && "italic")}>{ev.message}</p>
                  </div>
                </li>
              );
            })}
          </ol>
        )}
      </div>
    </section>
  );
}
