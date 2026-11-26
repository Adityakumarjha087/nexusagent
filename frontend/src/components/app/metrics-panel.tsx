import { Coins, Gauge, Timer } from "lucide-react";

import { formatCost, formatDuration, formatTokens } from "@/lib/format";
import type { RunMetrics } from "@/lib/types";
import { cn } from "@/lib/utils";

export function BudgetBar({ used, limit }: { used: number; limit: number }) {
  const pct = limit > 0 ? Math.min(100, Math.round((used / limit) * 100)) : 0;
  return (
    <div className="space-y-1">
      <div className="flex justify-between text-xs text-muted-foreground">
        <span>Token budget</span>
        <span className="tabular-nums">
          {formatTokens(used)} / {formatTokens(limit)} ({pct}%)
        </span>
      </div>
      <div
        className="h-2 w-full overflow-hidden rounded-full bg-muted"
        role="progressbar"
        aria-label="Token budget used"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={pct}
      >
        <div
          className={cn("h-full rounded-full transition-all", pct >= 100 ? "bg-red-500" : pct > 80 ? "bg-amber-500" : "bg-indigo-500")}
          style={{ width: `${pct}%` }}
        />
      </div>
    </div>
  );
}

export function MetricsPanel({ metrics }: { metrics: RunMetrics }) {
  const maxCost = Math.max(...metrics.agents.map((a) => a.cost_usd), 0.000001);
  return (
    <section aria-label="Cost and latency" className="space-y-4 rounded-xl border p-4">
      <div className="grid grid-cols-3 gap-3">
        <Stat icon={Coins} label="Cost" value={formatCost(metrics.cost_usd)} />
        <Stat icon={Gauge} label="Tokens" value={formatTokens(metrics.total_tokens)} />
        <Stat icon={Timer} label="Latency" value={formatDuration(metrics.latency_ms)} />
      </div>
      <BudgetBar used={metrics.total_tokens} limit={metrics.token_budget} />
      <div className="overflow-x-auto">
        <table className="w-full text-sm" aria-label="Per-agent metrics">
          <thead className="text-left text-xs text-muted-foreground">
            <tr>
              <th className="py-1 font-medium">Agent</th>
              <th className="py-1 text-right font-medium">LLM</th>
              <th className="py-1 text-right font-medium">Tools</th>
              <th className="py-1 text-right font-medium">Tokens</th>
              <th className="py-1 text-right font-medium">Cost</th>
              <th className="py-1 text-right font-medium">Time</th>
            </tr>
          </thead>
          <tbody>
            {metrics.agents.map((a) => (
              <tr key={a.agent} className="border-t">
                <td className="py-1.5 capitalize">
                  {a.agent.replace("_", " ")}
                  <div className="mt-1 h-1 rounded bg-muted">
                    <div className="h-1 rounded bg-indigo-500/70" style={{ width: `${(a.cost_usd / maxCost) * 100}%` }} />
                  </div>
                </td>
                <td className="py-1.5 text-right tabular-nums">{a.llm_calls}</td>
                <td className="py-1.5 text-right tabular-nums">{a.tool_calls}</td>
                <td className="py-1.5 text-right tabular-nums">{formatTokens(a.input_tokens + a.output_tokens)}</td>
                <td className="py-1.5 text-right tabular-nums">{formatCost(a.cost_usd)}</td>
                <td className="py-1.5 text-right tabular-nums">{formatDuration(a.node_latency_ms)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function Stat({ icon: Icon, label, value }: { icon: React.ElementType; label: string; value: string }) {
  return (
    <div className="rounded-lg bg-muted/50 p-2">
      <div className="flex items-center gap-1 text-xs text-muted-foreground">
        <Icon className="size-3.5" aria-hidden /> {label}
      </div>
      <div className="mt-0.5 text-lg font-semibold tabular-nums">{value}</div>
    </div>
  );
}
