"use client";

import { ExternalLink, FileText, Wifi, WifiOff } from "lucide-react";
import Link from "next/link";
import { use, useEffect, useState } from "react";

import { AgentGraph } from "@/components/app/agent-graph";
import { EventTimeline } from "@/components/app/event-timeline";
import { BudgetBar, MetricsPanel } from "@/components/app/metrics-panel";
import { PlanReview } from "@/components/app/plan-review";
import { RunControls } from "@/components/app/run-controls";
import { ErrorState, LoadingState } from "@/components/app/states";
import { StatusBadge } from "@/components/app/status-badge";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { buttonVariants } from "@/components/ui/button";
import { useRunStream } from "@/hooks/use-run-stream";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { RunMetrics } from "@/lib/types";
import { ACTIVE } from "@/lib/types";

export default function RunPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { user } = useAuth();
  const { run, events, derived, connection, error, refresh } = useRunStream(id);
  const [metrics, setMetrics] = useState<RunMetrics | null>(null);
  const lastStatus = derived.status ?? run?.status;

  const runStatus = run?.status;
  const eventBucket = Math.floor(events.length / 15);
  useEffect(() => {
    if (!runStatus) return;
    // Refresh at most every ~2s while events stream in, and once on every status change.
    const t = setTimeout(() => void api.metrics(id).then(setMetrics).catch(() => undefined), 250);
    return () => clearTimeout(t);
  }, [id, runStatus, eventBucket]);

  if (!run) return error ? <ErrorState message={error} onRetry={refresh} /> : <LoadingState rows={4} label="Loading run" />;

  const canWrite = !!user && (user.role === "admin" || (user.role === "researcher" && user.id === run.owner_id));
  const status = run.status;
  const active = ACTIVE.includes(status);

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start gap-3">
        <div className="min-w-0 flex-1">
          <h1 className="text-xl font-semibold leading-snug" data-testid="run-question">
            {run.question}
          </h1>
          <div className="mt-2 flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
            <StatusBadge status={status} />
            <Badge variant="secondary" className="capitalize">
              {run.depth}
            </Badge>
            <span>
              {run.llm_provider}/{run.llm_model || "default"}
            </span>
            <span className="flex items-center gap-1" aria-live="polite">
              {connection === "open" ? <Wifi className="size-3.5" aria-hidden /> : <WifiOff className="size-3.5" aria-hidden />}
              {connection === "open" ? "Live" : connection}
            </span>
            {run.trace_url && (
              <a href={run.trace_url} target="_blank" rel="noreferrer" className="flex items-center gap-1 hover:underline">
                Langfuse trace <ExternalLink className="size-3" aria-hidden />
              </a>
            )}
          </div>
        </div>
        {status === "completed" && (
          <Link href={`/runs/${run.id}/report`} className={buttonVariants({ size: "lg" })} data-testid="open-report">
            <FileText aria-hidden /> Open report
          </Link>
        )}
      </div>

      {status === "failed" && <ErrorState message={run.error ?? "The run failed."} />}
      {run.budget_exhausted && (
        <Alert>
          <AlertTitle>Token budget reached</AlertTitle>
          <AlertDescription>The run stopped gracefully and the writer compiled the evidence gathered so far.</AlertDescription>
        </Alert>
      )}

      <AgentGraph nodeStates={derived.nodeStates} visits={derived.visits} activeNode={derived.activeNode} />

      {status === "awaiting_approval" && lastStatus === "awaiting_approval" && (
        <PlanReview
          plan={run.plan}
          readOnly={!canWrite}
          onApprove={async (plan) => {
            await api.approve(run.id, plan);
            await refresh();
          }}
        />
      )}

      <div className="grid gap-5 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <EventTimeline events={events} />
        <div className="space-y-4">
          {active && canWrite && (
            <RunControls
              onStop={async () => void (await api.stop(run.id))}
              onCancel={async () => void (await api.cancel(run.id))}
              onRedirect={async (message) => void (await api.redirect(run.id, message))}
            />
          )}
          {active && derived.budgetLimit > 0 && (
            <div className="rounded-xl border p-4">
              <BudgetBar used={derived.budgetUsed} limit={derived.budgetLimit} />
            </div>
          )}
          {metrics && metrics.agents.length > 0 && <MetricsPanel metrics={metrics} />}
          {run.plan.length > 0 && status !== "awaiting_approval" && (
            <section className="rounded-xl border p-4" aria-label="Research plan">
              <h2 className="mb-2 text-sm font-semibold">Plan</h2>
              <ol className="list-decimal space-y-1 pl-5 text-sm">
                {run.plan.map((p) => (
                  <li key={p.id}>{p.question}</li>
                ))}
              </ol>
              {run.guidance.length > 0 && (
                <p className="mt-2 text-xs text-muted-foreground">Guidance: {run.guidance.join(" · ")}</p>
              )}
            </section>
          )}
        </div>
      </div>
    </div>
  );
}
