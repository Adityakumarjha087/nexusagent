"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { api, tokenStore, WS_URL } from "@/lib/api";
import { deriveRunState, mergeEvents } from "@/lib/run-state";
import type { RunDetail, RunEvent } from "@/lib/types";
import { TERMINAL } from "@/lib/types";

export type ConnectionState = "connecting" | "open" | "closed" | "error";

type ServerMessage =
  | { type: "snapshot"; run: RunDetail }
  | { type: "event"; event: RunEvent }
  | { type: "pong" | "ack"; action?: string }
  | { type: "error"; message: string };

/**
 * Subscribes to a run over WebSocket: receives a snapshot + backlog, then live events.
 * Reconnects with exponential backoff and resumes from the last seen sequence number.
 */
export function useRunStream(runId: string) {
  const [run, setRun] = useState<RunDetail | null>(null);
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [connection, setConnection] = useState<ConnectionState>("connecting");
  const [error, setError] = useState<string | null>(null);
  const lastSeq = useRef(0);
  const socket = useRef<WebSocket | null>(null);
  const attempts = useRef(0);
  const terminal = useRef(false);

  const refresh = useCallback(async () => {
    try {
      const fresh = await api.getRun(runId);
      setRun(fresh);
      terminal.current = TERMINAL.includes(fresh.status);
      return fresh;
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load run");
      return null;
    }
  }, [runId]);

  useEffect(() => {
    let disposed = false;
    let timer: ReturnType<typeof setTimeout> | undefined;

    const connect = () => {
      const tokens = tokenStore.load();
      if (!tokens || disposed) return;
      setConnection("connecting");
      const ws = new WebSocket(
        `${WS_URL}/api/v1/ws/runs/${runId}?token=${encodeURIComponent(tokens.access_token)}&after=${lastSeq.current}`,
      );
      socket.current = ws;
      ws.onopen = () => {
        attempts.current = 0;
        setConnection("open");
        setError(null);
      };
      ws.onmessage = (msg) => {
        const data = JSON.parse(msg.data as string) as ServerMessage;
        if (data.type === "snapshot") {
          setRun(data.run);
          terminal.current = TERMINAL.includes(data.run.status);
        } else if (data.type === "event") {
          lastSeq.current = Math.max(lastSeq.current, data.event.seq);
          setEvents((prev) => mergeEvents(prev, [data.event]));
          if (data.event.type === "run_status") void refresh();
        } else if (data.type === "error") {
          setError(data.message);
        }
      };
      ws.onerror = () => setConnection("error");
      ws.onclose = (ev) => {
        socket.current = null;
        if (disposed) return;
        setConnection("closed");
        if (ev.code === 4401 || ev.code === 4404) {
          setError(ev.reason || "Not authorised to view this run");
          return;
        }
        if (terminal.current) return;
        attempts.current += 1;
        const delay = Math.min(10_000, 500 * 2 ** attempts.current);
        timer = setTimeout(connect, delay);
      };
    };

    connect();
    return () => {
      disposed = true;
      if (timer) clearTimeout(timer);
      socket.current?.close();
    };
  }, [runId, refresh]);

  const send = useCallback((payload: Record<string, unknown>) => {
    if (socket.current?.readyState === WebSocket.OPEN) {
      socket.current.send(JSON.stringify(payload));
      return true;
    }
    return false;
  }, []);

  const derived = useMemo(() => deriveRunState(events, run?.status ?? null), [events, run?.status]);
  return { run, events, derived, connection, error, refresh, send };
}
