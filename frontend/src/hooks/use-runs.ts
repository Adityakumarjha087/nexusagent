"use client";

import { useCallback, useEffect, useState } from "react";

import { api } from "@/lib/api";
import type { RunPage, RunStatus } from "@/lib/types";

export function useRuns(params: { status?: RunStatus | ""; q?: string; page?: number; page_size?: number }) {
  const [data, setData] = useState<RunPage | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const { status, q, page, page_size } = params;

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setData(await api.listRuns({ status, q, page, page_size }));
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load sessions");
    } finally {
      setLoading(false);
    }
  }, [status, q, page, page_size]);

  useEffect(() => {
    const t = setTimeout(load, q ? 250 : 0);
    return () => clearTimeout(t);
  }, [load, q]);

  return { data, error, loading, reload: load };
}
