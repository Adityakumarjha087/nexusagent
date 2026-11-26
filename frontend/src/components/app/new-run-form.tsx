"use client";

import { Loader2, Sparkles } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import type { Depth } from "@/lib/types";
import { cn } from "@/lib/utils";

export const DEPTH_OPTIONS: { value: Depth; label: string; description: string }[] = [
  { value: "quick", label: "Quick", description: "2 sub-questions · 2 sources each · no critic loop" },
  { value: "standard", label: "Standard", description: "4 sub-questions · 3 sources each · 1 critic loop" },
  { value: "deep", label: "Deep", description: "6 sub-questions · 5 sources each · 2 critic loops" },
];

export const EXAMPLE_QUESTIONS = [
  "What is the current state of solid-state batteries for electric vehicles?",
  "What are the benefits and risks of AI agents in the enterprise?",
  "How does remote work affect employee productivity?",
];

export interface NewRunValues {
  question: string;
  depth: Depth;
  token_budget: number;
  auto_approve: boolean;
}

export function NewRunForm({
  onSubmit,
  disabled,
}: {
  onSubmit: (values: NewRunValues) => Promise<void>;
  disabled?: boolean;
}) {
  const [question, setQuestion] = useState("");
  const [depth, setDepth] = useState<Depth>("standard");
  const [budget, setBudget] = useState(60000);
  const [autoApprove, setAutoApprove] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = question.trim();
    if (trimmed.length < 10) {
      setError("Please ask a question of at least 10 characters.");
      return;
    }
    if (!Number.isFinite(budget) || budget < 2000) {
      setError("Token budget must be at least 2,000.");
      return;
    }
    setError(null);
    setSubmitting(true);
    try {
      await onSubmit({ question: trimmed, depth, token_budget: budget, auto_approve: autoApprove });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start the research run");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <form onSubmit={submit} className="space-y-5" aria-label="New research">
      <div className="space-y-2">
        <Label htmlFor="question">Research question</Label>
        <Textarea
          id="question"
          name="question"
          placeholder="e.g. What is the current state of solid-state batteries for electric vehicles?"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          rows={3}
          maxLength={2000}
          aria-invalid={!!error}
          aria-describedby={error ? "question-error" : undefined}
        />
        <div className="flex flex-wrap gap-2">
          {EXAMPLE_QUESTIONS.map((q) => (
            <button
              key={q}
              type="button"
              onClick={() => setQuestion(q)}
              className="rounded-full border px-3 py-1 text-xs text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
            >
              {q}
            </button>
          ))}
        </div>
      </div>

      <fieldset className="space-y-2">
        <legend className="text-sm font-medium">Depth</legend>
        <div className="grid gap-2 sm:grid-cols-3" role="radiogroup" aria-label="Research depth">
          {DEPTH_OPTIONS.map((opt) => (
            <label
              key={opt.value}
              className={cn(
                "cursor-pointer rounded-lg border p-3 text-sm transition-colors hover:bg-muted/60 has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-ring",
                depth === opt.value && "border-primary bg-muted",
              )}
            >
              <input
                type="radio"
                name="depth"
                value={opt.value}
                checked={depth === opt.value}
                onChange={() => setDepth(opt.value)}
                className="sr-only"
              />
              <span className="font-medium">{opt.label}</span>
              <span className="mt-1 block text-xs text-muted-foreground">{opt.description}</span>
            </label>
          ))}
        </div>
      </fieldset>

      <div className="grid gap-4 sm:grid-cols-2">
        <div className="space-y-2">
          <Label htmlFor="budget">Token budget</Label>
          <Input
            id="budget"
            type="number"
            min={2000}
            step={1000}
            value={budget}
            onChange={(e) => setBudget(Number(e.target.value))}
          />
          <p className="text-xs text-muted-foreground">The run stops gracefully and writes a report when exhausted.</p>
        </div>
        <div className="flex items-start justify-between gap-3 rounded-lg border p-3">
          <div>
            <Label htmlFor="auto-approve">Auto-approve plan</Label>
            <p className="text-xs text-muted-foreground">Skip the human review step before research starts.</p>
          </div>
          <Switch id="auto-approve" checked={autoApprove} onCheckedChange={(v) => setAutoApprove(Boolean(v))} />
        </div>
      </div>

      {error && (
        <p id="question-error" role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      <Button type="submit" size="lg" disabled={disabled || submitting} className="w-full sm:w-auto">
        {submitting ? <Loader2 className="animate-spin" aria-hidden /> : <Sparkles aria-hidden />}
        Start research
      </Button>
    </form>
  );
}
