"use client";

import { ArrowDown, ArrowUp, Check, Loader2, Plus, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import type { PlanItem } from "@/lib/types";

export type EditablePlanItem = Pick<PlanItem, "id" | "question" | "rationale">;

export function PlanReview({
  plan,
  onApprove,
  readOnly,
}: {
  plan: PlanItem[];
  onApprove: (plan: EditablePlanItem[] | undefined) => Promise<void>;
  readOnly?: boolean;
}) {
  const [items, setItems] = useState<EditablePlanItem[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setItems(plan.map(({ id, question, rationale }) => ({ id, question, rationale })));
  }, [plan]);

  const edited =
    items.length !== plan.length || items.some((item, i) => item.question !== plan[i]?.question);
  const update = (index: number, question: string) =>
    setItems((prev) => prev.map((item, i) => (i === index ? { ...item, question } : item)));
  const move = (index: number, delta: number) =>
    setItems((prev) => {
      const next = [...prev];
      const [item] = next.splice(index, 1);
      next.splice(index + delta, 0, item);
      return next;
    });

  const approve = async () => {
    const cleaned = items.map((i) => ({ ...i, question: i.question.trim() })).filter((i) => i.question.length >= 3);
    if (cleaned.length === 0) {
      setError("The plan needs at least one sub-question.");
      return;
    }
    setError(null);
    setBusy(true);
    try {
      await onApprove(edited ? cleaned : undefined);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Approval failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card className="border-amber-500/50" data-testid="plan-review">
      <CardHeader>
        <CardTitle>Review the research plan</CardTitle>
        <CardDescription>
          The Planner proposed these sub-questions. Edit, reorder, add or remove them, then approve to start research.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <ol className="space-y-2">
          {items.map((item, i) => (
            <li key={item.id || i} className="flex items-center gap-2">
              <span className="w-6 text-right text-sm tabular-nums text-muted-foreground">{i + 1}.</span>
              <Input
                aria-label={`Sub-question ${i + 1}`}
                value={item.question}
                disabled={readOnly}
                onChange={(e) => update(i, e.target.value)}
              />
              {!readOnly && (
                <div className="flex shrink-0">
                  <Button variant="ghost" size="icon-sm" aria-label="Move up" disabled={i === 0} onClick={() => move(i, -1)}>
                    <ArrowUp />
                  </Button>
                  <Button
                    variant="ghost"
                    size="icon-sm"
                    aria-label="Move down"
                    disabled={i === items.length - 1}
                    onClick={() => move(i, 1)}
                  >
                    <ArrowDown />
                  </Button>
                  <Button
                    variant="ghost"
                    size="icon-sm"
                    aria-label={`Remove sub-question ${i + 1}`}
                    onClick={() => setItems((prev) => prev.filter((_, j) => j !== i))}
                  >
                    <Trash2 />
                  </Button>
                </div>
              )}
            </li>
          ))}
        </ol>
        {error && (
          <p role="alert" className="mt-2 text-sm text-destructive">
            {error}
          </p>
        )}
      </CardContent>
      {!readOnly && (
        <CardFooter className="flex flex-wrap gap-2">
          <Button
            variant="outline"
            disabled={items.length >= 12}
            onClick={() => setItems((prev) => [...prev, { id: "", question: "", rationale: "Added by reviewer" }])}
          >
            <Plus aria-hidden /> Add sub-question
          </Button>
          <Button onClick={approve} disabled={busy} className="ml-auto">
            {busy ? <Loader2 className="animate-spin" aria-hidden /> : <Check aria-hidden />}
            {edited ? "Approve edited plan" : "Approve plan"}
          </Button>
        </CardFooter>
      )}
    </Card>
  );
}
