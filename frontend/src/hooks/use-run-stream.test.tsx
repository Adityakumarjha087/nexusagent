import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { tokenStore } from "@/lib/api";
import { RUN } from "@/test/fixtures";

import { useRunStream } from "./use-run-stream";

class MockSocket {
  static instances: MockSocket[] = [];
  static OPEN = 1;
  readyState = 0;
  sent: string[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((m: { data: string }) => void) | null = null;
  onclose: ((e: { code: number; reason: string }) => void) | null = null;
  onerror: (() => void) | null = null;
  constructor(public url: string) {
    MockSocket.instances.push(this);
  }
  open() {
    this.readyState = 1;
    this.onopen?.();
  }
  push(payload: unknown) {
    this.onmessage?.({ data: JSON.stringify(payload) });
  }
  send(data: string) {
    this.sent.push(data);
  }
  close() {
    this.readyState = 3;
  }
  drop(code = 1006) {
    this.readyState = 3;
    this.onclose?.({ code, reason: "" });
  }
}

const event = (seq: number, type = "thought", data: Record<string, unknown> = {}) => ({
  seq,
  type,
  agent: "planner",
  message: `e${seq}`,
  data,
  created_at: "",
});

describe("useRunStream", () => {
  beforeEach(() => {
    MockSocket.instances = [];
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.stubGlobal("WebSocket", MockSocket);
    tokenStore.set({ access_token: "tok", refresh_token: "r", token_type: "bearer", expires_in: 900 });
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ ...RUN, status: "running", plan: [], sources: [], critique: {}, guidance: [], report_md: null, error: null, trace_url: null }), {
        status: 200,
        headers: { "content-type": "application/json" },
      }),
    );
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    tokenStore.set(null);
  });

  it("applies snapshot + events and resumes from the last seq after a drop", async () => {
    const { result } = renderHook(() => useRunStream("run1"));
    const first = MockSocket.instances[0];
    expect(first.url).toContain("/api/v1/ws/runs/run1?token=tok&after=0");
    act(() => {
      first.open();
      first.push({ type: "snapshot", run: { ...RUN, status: "running" } });
      first.push({ type: "event", event: event(1, "node_start") });
      first.push({ type: "event", event: event(2) });
      first.push({ type: "event", event: event(2) }); // duplicate is ignored
    });
    expect(result.current.connection).toBe("open");
    expect(result.current.events.map((e) => e.seq)).toEqual([1, 2]);
    expect(result.current.derived.activeNode).toBe("planner");

    act(() => first.drop());
    expect(result.current.connection).toBe("closed");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1100);
    });
    const second = MockSocket.instances[1];
    expect(second.url).toContain("after=2");
    act(() => {
      second.open();
      second.push({ type: "event", event: event(3) });
    });
    expect(result.current.events.map((e) => e.seq)).toEqual([1, 2, 3]);
    expect(result.current.send({ action: "ping" })).toBe(true);
    expect(second.sent).toEqual(['{"action":"ping"}']);
  });

  it("does not reconnect after an auth rejection and surfaces the error", async () => {
    const { result } = renderHook(() => useRunStream("run1"));
    act(() => MockSocket.instances[0].drop(4401));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000);
    });
    expect(MockSocket.instances).toHaveLength(1);
    await waitFor(() => expect(result.current.error).toMatch(/not authorised/i));
  });
});
