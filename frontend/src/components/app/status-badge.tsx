import { CheckCircle2, CircleDashed, Clock, Loader2, PauseCircle, XCircle } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { STATUS_LABEL } from "@/lib/format";
import type { RunStatus } from "@/lib/types";
import { cn } from "@/lib/utils";

const STYLES: Record<RunStatus, { className: string; icon: React.ElementType; spin?: boolean }> = {
  queued: { className: "border-slate-400/40 text-slate-600 dark:text-slate-300", icon: Clock },
  planning: { className: "border-sky-500/40 text-sky-700 dark:text-sky-300", icon: Loader2, spin: true },
  awaiting_approval: { className: "border-amber-500/50 text-amber-700 dark:text-amber-300", icon: PauseCircle },
  running: { className: "border-indigo-500/40 text-indigo-700 dark:text-indigo-300", icon: Loader2, spin: true },
  completed: { className: "border-emerald-500/40 text-emerald-700 dark:text-emerald-300", icon: CheckCircle2 },
  failed: { className: "border-red-500/40 text-red-700 dark:text-red-300", icon: XCircle },
  cancelled: { className: "border-slate-400/40 text-muted-foreground", icon: CircleDashed },
};

export function StatusBadge({ status, className }: { status: RunStatus; className?: string }) {
  const style = STYLES[status];
  const Icon = style.icon;
  return (
    <Badge variant="outline" className={cn("gap-1", style.className, className)} data-testid="status-badge" data-status={status}>
      <Icon className={cn("size-3", style.spin && "animate-spin")} aria-hidden />
      {STATUS_LABEL[status]}
    </Badge>
  );
}
