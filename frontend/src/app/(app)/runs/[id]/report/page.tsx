"use client";

import { ArrowLeft, Download, FileDown } from "lucide-react";
import Link from "next/link";
import { use, useEffect, useState } from "react";
import { toast } from "sonner";

import { ReportView } from "@/components/app/report-view";
import { EmptyState, ErrorState, LoadingState } from "@/components/app/states";
import { StatusBadge } from "@/components/app/status-badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { api, download } from "@/lib/api";
import { formatCost, formatDuration, formatTokens } from "@/lib/format";
import type { RunDetail } from "@/lib/types";

export default function ReportPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const [run, setRun] = useState<RunDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = () =>
    api
      .getRun(id)
      .then((r) => {
        setRun(r);
        setError(null);
      })
      .catch((e: unknown) => setError(e instanceof Error ? e.message : "Failed to load report"));

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  if (error) return <ErrorState message={error} onRetry={load} />;
  if (!run) return <LoadingState rows={6} label="Loading report" />;

  const exportAs = (format: "md" | "pdf") =>
    download(`/runs/${id}/export?format=${format}`, `report.${format}`).catch((e: unknown) =>
      toast.error(e instanceof Error ? e.message : "Export failed"),
    );

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-2">
        <Link href={`/runs/${id}`} className={buttonVariants({ variant: "ghost", size: "sm" })}>
          <ArrowLeft aria-hidden /> Live view
        </Link>
        <StatusBadge status={run.status} />
        <span className="text-sm text-muted-foreground">
          {run.sources.length} sources · {formatTokens(run.tokens_input + run.tokens_output)} tokens ·{" "}
          {formatCost(run.cost_usd)} · {formatDuration(run.latency_ms)}
        </span>
        {run.report_md && (
          <div className="ml-auto flex gap-2">
            <Button variant="outline" size="sm" onClick={() => exportAs("md")}>
              <Download aria-hidden /> Markdown
            </Button>
            <Button variant="outline" size="sm" onClick={() => exportAs("pdf")}>
              <FileDown aria-hidden /> PDF
            </Button>
          </div>
        )}
      </div>
      {run.report_md ? (
        <ReportView markdown={run.report_md} sources={run.sources} />
      ) : (
        <EmptyState
          title="Report not ready yet"
          description="The writer has not produced a report for this run."
          action={
            <Link href={`/runs/${id}`} className={buttonVariants({ variant: "outline" })}>
              Watch the run live
            </Link>
          }
        />
      )}
    </div>
  );
}
