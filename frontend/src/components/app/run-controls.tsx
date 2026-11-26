"use client";

import { CircleStop, Compass, X } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

export function RunControls({
  onStop,
  onCancel,
  onRedirect,
}: {
  onStop: () => Promise<void>;
  onCancel: () => Promise<void>;
  onRedirect: (message: string) => Promise<void>;
}) {
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState<string | null>(null);

  const run = async (key: string, fn: () => Promise<void>, success: string) => {
    setBusy(key);
    try {
      await fn();
      toast.success(success);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Action failed");
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="flex flex-col gap-2 rounded-xl border p-3" aria-label="Run controls">
      <form
        className="flex gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          const text = message.trim();
          if (text.length < 3) return;
          void run("redirect", () => onRedirect(text), "Redirect sent — the planner will re-plan").then(() => setMessage(""));
        }}
      >
        <Input
          aria-label="Redirect instruction"
          placeholder="Redirect mid-run, e.g. “Focus on manufacturing cost”"
          value={message}
          onChange={(e) => setMessage(e.target.value)}
          maxLength={500}
        />
        <Button type="submit" variant="secondary" disabled={busy !== null || message.trim().length < 3}>
          <Compass aria-hidden /> Redirect
        </Button>
      </form>
      <div className="flex gap-2">
        <Button
          variant="outline"
          className="flex-1"
          disabled={busy !== null}
          onClick={() => run("stop", onStop, "Stopping — the writer will use evidence gathered so far")}
        >
          <CircleStop aria-hidden /> Stop &amp; write report
        </Button>
        <Button variant="destructive" disabled={busy !== null} onClick={() => run("cancel", onCancel, "Run cancelled")}>
          <X aria-hidden /> Cancel
        </Button>
      </div>
    </div>
  );
}

