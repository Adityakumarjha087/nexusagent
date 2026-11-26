"use client";

import { Search } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";

import { ForkDialog } from "@/components/app/fork-dialog";
import { RunList } from "@/components/app/run-list";
import { EmptyState, ErrorState, LoadingState } from "@/components/app/states";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useRuns } from "@/hooks/use-runs";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { STATUS_LABEL } from "@/lib/format";
import type { RunStatus, RunSummary } from "@/lib/types";

const PAGE_SIZE = 10;

export default function SessionsPage() {
  const router = useRouter();
  const { canWrite } = useAuth();
  const [q, setQ] = useState("");
  const [status, setStatus] = useState<RunStatus | "">("");
  const [page, setPage] = useState(1);
  const [forking, setForking] = useState<RunSummary | null>(null);
  const { data, error, loading, reload } = useRuns({ q, status, page, page_size: PAGE_SIZE });
  const pages = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1;

  const onError = (e: unknown) => toast.error(e instanceof Error ? e.message : "Action failed");

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-3">
        <div>
          <h1 className="text-2xl font-semibold">Research history</h1>
          <p className="text-sm text-muted-foreground">Browse, re-run or fork past research sessions.</p>
        </div>
        <div className="ml-auto flex flex-wrap gap-2">
          <div className="relative">
            <Search className="absolute left-2.5 top-2 size-4 text-muted-foreground" aria-hidden />
            <Input
              aria-label="Search sessions"
              placeholder="Search questions…"
              className="w-64 pl-8"
              value={q}
              onChange={(e) => {
                setQ(e.target.value);
                setPage(1);
              }}
            />
          </div>
          <select
            aria-label="Filter by status"
            className="h-8 rounded-md border bg-background px-2 text-sm"
            value={status}
            onChange={(e) => {
              setStatus(e.target.value as RunStatus | "");
              setPage(1);
            }}
          >
            <option value="">All statuses</option>
            {Object.entries(STATUS_LABEL).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </div>
      </div>

      {loading && !data ? (
        <LoadingState rows={5} />
      ) : error ? (
        <ErrorState message={error} onRetry={reload} />
      ) : data && data.items.length > 0 ? (
        <>
          <RunList
            runs={data.items}
            onRerun={
              canWrite
                ? (run) =>
                    api
                      .rerun(run.id)
                      .then((r) => {
                        toast.success("Re-run started");
                        router.push(`/runs/${r.id}`);
                      })
                      .catch(onError)
                : undefined
            }
            onFork={canWrite ? setForking : undefined}
            onDelete={
              canWrite
                ? (run) => {
                    if (!window.confirm("Delete this research session?")) return;
                    api
                      .deleteRun(run.id)
                      .then(() => {
                        toast.success("Session deleted");
                        void reload();
                      })
                      .catch(onError);
                  }
                : undefined
            }
          />
          <div className="flex items-center justify-between text-sm text-muted-foreground">
            <span>
              {data.total} session{data.total === 1 ? "" : "s"}
            </span>
            <div className="flex items-center gap-2">
              <Button variant="outline" size="sm" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>
                Previous
              </Button>
              <span>
                Page {page} of {pages}
              </span>
              <Button variant="outline" size="sm" disabled={page >= pages} onClick={() => setPage((p) => p + 1)}>
                Next
              </Button>
            </div>
          </div>
        </>
      ) : (
        <EmptyState title="No sessions found" description={q || status ? "Try a different search or filter." : undefined} />
      )}

      <ForkDialog
        run={forking}
        onClose={() => setForking(null)}
        onSubmit={async (run, values) => {
          try {
            const forked = await api.fork(run.id, values);
            toast.success("Forked session started");
            setForking(null);
            router.push(`/runs/${forked.id}`);
          } catch (e) {
            onError(e);
          }
        }}
      />
    </div>
  );
}
