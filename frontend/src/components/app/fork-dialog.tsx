"use client";

import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import type { Depth, RunSummary } from "@/lib/types";

export interface ForkValues {
  question?: string;
  depth: Depth;
  auto_approve: boolean;
  reuse_plan: boolean;
}

export function ForkDialog({
  run,
  onClose,
  onSubmit,
}: {
  run: RunSummary | null;
  onClose: () => void;
  onSubmit: (run: RunSummary, values: ForkValues) => Promise<void>;
}) {
  const [question, setQuestion] = useState("");
  const [depth, setDepth] = useState<Depth>("standard");
  const [autoApprove, setAutoApprove] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (run) {
      setQuestion(run.question);
      setDepth(run.depth);
      setAutoApprove(false);
    }
  }, [run]);

  if (!run) return null;
  const changedQuestion = question.trim() !== run.question;

  return (
    <Dialog open={!!run} onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Fork research session</DialogTitle>
          <DialogDescription>
            Start a new session from this one. Keep the question to reuse its plan, or edit it to re-plan.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          <div className="space-y-2">
            <Label htmlFor="fork-question">Question</Label>
            <Textarea id="fork-question" value={question} rows={3} onChange={(e) => setQuestion(e.target.value)} />
          </div>
          <div className="space-y-2">
            <Label htmlFor="fork-depth">Depth</Label>
            <select
              id="fork-depth"
              value={depth}
              onChange={(e) => setDepth(e.target.value as Depth)}
              className="h-9 w-full rounded-md border bg-background px-3 text-sm"
            >
              <option value="quick">Quick</option>
              <option value="standard">Standard</option>
              <option value="deep">Deep</option>
            </select>
          </div>
          <div className="flex items-center justify-between">
            <Label htmlFor="fork-auto">Auto-approve plan</Label>
            <Switch id="fork-auto" checked={autoApprove} onCheckedChange={(v) => setAutoApprove(Boolean(v))} />
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button
            disabled={busy || question.trim().length < 10}
            onClick={async () => {
              setBusy(true);
              try {
                await onSubmit(run, {
                  question: changedQuestion ? question.trim() : undefined,
                  depth,
                  auto_approve: autoApprove,
                  reuse_plan: !changedQuestion,
                });
              } finally {
                setBusy(false);
              }
            }}
          >
            Fork session
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
