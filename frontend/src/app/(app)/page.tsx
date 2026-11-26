"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { toast } from "sonner";

import { NewRunForm } from "@/components/app/new-run-form";
import { RunList } from "@/components/app/run-list";
import { EmptyState, ErrorState, LoadingState } from "@/components/app/states";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useRuns } from "@/hooks/use-runs";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";

export default function DashboardPage() {
  const router = useRouter();
  const { canWrite } = useAuth();
  const { data, error, loading, reload } = useRuns({ page_size: 5 });

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
      <Card>
        <CardHeader>
          <CardTitle className="text-xl">Ask a research question</CardTitle>
          <CardDescription>
            A Planner, Researcher, Critic and Writer collaborate to produce a cited report. Every step streams live.
          </CardDescription>
        </CardHeader>
        <CardContent>
          {canWrite ? (
            <NewRunForm
              onSubmit={async (values) => {
                const run = await api.createRun(values);
                toast.success("Research started");
                router.push(`/runs/${run.id}`);
              }}
            />
          ) : (
            <p className="text-sm text-muted-foreground">Your role is read-only. Browse existing sessions in History.</p>
          )}
        </CardContent>
      </Card>
      <section aria-labelledby="recent-heading" className="space-y-3">
        <div className="flex items-center justify-between">
          <h2 id="recent-heading" className="font-semibold">
            Recent sessions
          </h2>
          <Link href="/sessions" className="text-sm text-muted-foreground hover:underline">
            View all
          </Link>
        </div>
        {loading && !data ? (
          <LoadingState />
        ) : error ? (
          <ErrorState message={error} onRetry={reload} />
        ) : data && data.items.length > 0 ? (
          <RunList runs={data.items} />
        ) : (
          <EmptyState title="No research yet" description="Start your first research run to see it here." />
        )}
      </section>
    </div>
  );
}
