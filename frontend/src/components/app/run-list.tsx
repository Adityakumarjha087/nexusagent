"use client";

import { GitFork, RotateCcw, Trash2 } from "lucide-react";
import Link from "next/link";

import { StatusBadge } from "@/components/app/status-badge";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { formatCost, formatDuration, formatRelative, formatTokens } from "@/lib/format";
import type { RunSummary } from "@/lib/types";

export interface RunActions {
  onRerun?: (run: RunSummary) => void;
  onFork?: (run: RunSummary) => void;
  onDelete?: (run: RunSummary) => void;
}

export function RunList({ runs, onRerun, onFork, onDelete }: { runs: RunSummary[] } & RunActions) {
  return (
    <ul className="divide-y rounded-xl border" aria-label="Research sessions">
      {runs.map((run) => (
        <li key={run.id} className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center" data-testid="run-row">
          <div className="min-w-0 flex-1">
            <Link
              href={run.status === "completed" ? `/runs/${run.id}/report` : `/runs/${run.id}`}
              className="line-clamp-1 font-medium hover:underline"
            >
              {run.title || run.question}
            </Link>
            <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
              <StatusBadge status={run.status} />
              <Badge variant="secondary" className="capitalize">
                {run.depth}
              </Badge>
              {run.parent_kind && <Badge variant="outline">{run.parent_kind === "fork" ? "Forked" : "Re-run"}</Badge>}
              {run.budget_exhausted && <Badge variant="destructive">Budget hit</Badge>}
              <span>{formatTokens(run.tokens_input + run.tokens_output)} tokens</span>
              <span>{formatCost(run.cost_usd)}</span>
              {run.latency_ms > 0 && <span>{formatDuration(run.latency_ms)}</span>}
              <span>{formatRelative(run.created_at)}</span>
            </div>
          </div>
          <div className="flex shrink-0 gap-1">
            <Link href={`/runs/${run.id}`} className={buttonVariants({ variant: "ghost", size: "sm" })}>
              Live view
            </Link>
            {onRerun && (
              <Button variant="ghost" size="icon-sm" aria-label={`Re-run ${run.question}`} onClick={() => onRerun(run)}>
                <RotateCcw />
              </Button>
            )}
            {onFork && (
              <Button variant="ghost" size="icon-sm" aria-label={`Fork ${run.question}`} onClick={() => onFork(run)}>
                <GitFork />
              </Button>
            )}
            {onDelete && (
              <Button variant="ghost" size="icon-sm" aria-label={`Delete ${run.question}`} onClick={() => onDelete(run)}>
                <Trash2 />
              </Button>
            )}
          </div>
        </li>
      ))}
    </ul>
  );
}
