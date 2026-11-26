import type {
  AuthResponse,
  Depth,
  PlanItem,
  RunDetail,
  RunEvent,
  RunMetrics,
  RunPage,
  RunStatus,
  TokenPair,
  User,
} from "./types";

export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:20401").replace(/\/$/, "");
export const WS_URL = API_URL.replace(/^http/, "ws");
const PREFIX = "/api/v1";
const STORAGE_KEY = "nexusagent.tokens";

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public details?: unknown,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

type Listener = (tokens: TokenPair | null) => void;

class TokenStore {
  private tokens: TokenPair | null = null;
  private listeners = new Set<Listener>();

  load(): TokenPair | null {
    if (this.tokens || typeof window === "undefined") return this.tokens;
    try {
      const raw = window.localStorage.getItem(STORAGE_KEY);
      this.tokens = raw ? (JSON.parse(raw) as TokenPair) : null;
    } catch {
      this.tokens = null;
    }
    return this.tokens;
  }

  set(tokens: TokenPair | null) {
    this.tokens = tokens;
    if (typeof window !== "undefined") {
      if (tokens) window.localStorage.setItem(STORAGE_KEY, JSON.stringify(tokens));
      else window.localStorage.removeItem(STORAGE_KEY);
    }
    this.listeners.forEach((l) => l(tokens));
  }

  subscribe(listener: Listener) {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }
}

export const tokenStore = new TokenStore();
let refreshing: Promise<boolean> | null = null;

async function refreshTokens(): Promise<boolean> {
  const current = tokenStore.load();
  if (!current) return false;
  refreshing ??= (async () => {
    try {
      const res = await fetch(`${API_URL}${PREFIX}/auth/refresh`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refresh_token: current.refresh_token }),
      });
      if (!res.ok) {
        tokenStore.set(null);
        return false;
      }
      tokenStore.set((await res.json()) as TokenPair);
      return true;
    } catch {
      return false;
    }
  })().finally(() => {
    refreshing = null;
  });
  return refreshing;
}

async function parseError(res: Response): Promise<ApiError> {
  try {
    const body = (await res.json()) as { error?: { code: string; message: string; details?: unknown } };
    if (body.error) return new ApiError(res.status, body.error.code, body.error.message, body.error.details);
  } catch {
    /* non-JSON error body */
  }
  return new ApiError(res.status, "http_error", res.statusText || `Request failed (${res.status})`);
}

export async function request<T>(path: string, init: RequestInit = {}, retry = true): Promise<T> {
  const tokens = tokenStore.load();
  const headers = new Headers(init.headers);
  if (init.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  if (tokens) headers.set("Authorization", `Bearer ${tokens.access_token}`);
  let res: Response;
  try {
    res = await fetch(`${API_URL}${PREFIX}${path}`, { ...init, headers });
  } catch {
    throw new ApiError(0, "network_error", "Cannot reach the NexusAgent API. Is the backend running?");
  }
  if (res.status === 401 && retry && tokens && (await refreshTokens())) {
    return request<T>(path, init, false);
  }
  if (!res.ok) throw await parseError(res);
  if (res.status === 204) return undefined as T;
  const type = res.headers.get("content-type") ?? "";
  return (type.includes("application/json") ? await res.json() : await res.text()) as T;
}

export async function download(path: string, fallbackName: string): Promise<void> {
  const tokens = tokenStore.load();
  const res = await fetch(`${API_URL}${PREFIX}${path}`, {
    headers: tokens ? { Authorization: `Bearer ${tokens.access_token}` } : {},
  });
  if (!res.ok) throw await parseError(res);
  const blob = await res.blob();
  const disposition = res.headers.get("content-disposition") ?? "";
  const name = /filename="([^"]+)"/.exec(disposition)?.[1] ?? fallbackName;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}

const json = (body: unknown) => ({ method: "POST", body: JSON.stringify(body) });

export const api = {
  register: (email: string, password: string, full_name: string) =>
    request<AuthResponse>("/auth/register", json({ email, password, full_name })),
  login: (email: string, password: string) => request<AuthResponse>("/auth/login", json({ email, password })),
  logout: (refresh_token: string) => request<void>("/auth/logout", json({ refresh_token })),
  me: () => request<User>("/auth/me"),

  listRuns: (params: { status?: RunStatus | ""; q?: string; page?: number; page_size?: number } = {}) => {
    const search = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== "") search.set(k, String(v));
    });
    return request<RunPage>(`/runs?${search.toString()}`);
  },
  createRun: (body: { question: string; depth: Depth; token_budget?: number; auto_approve: boolean }) =>
    request<RunDetail>("/runs", json(body)),
  getRun: (id: string) => request<RunDetail>(`/runs/${id}`),
  events: (id: string, after = 0) => request<RunEvent[]>(`/runs/${id}/events?after=${after}`),
  metrics: (id: string) => request<RunMetrics>(`/runs/${id}/metrics`),
  approve: (id: string, plan?: Pick<PlanItem, "id" | "question" | "rationale">[]) =>
    request<RunDetail>(`/runs/${id}/approve`, json(plan ? { plan } : {})),
  redirect: (id: string, message: string) => request<{ status: string }>(`/runs/${id}/redirect`, json({ message })),
  stop: (id: string) => request<{ status: string }>(`/runs/${id}/stop`, { method: "POST" }),
  cancel: (id: string) => request<{ status: string }>(`/runs/${id}/cancel`, { method: "POST" }),
  rerun: (id: string) => request<RunDetail>(`/runs/${id}/rerun`, { method: "POST" }),
  fork: (
    id: string,
    body: { question?: string; depth?: Depth; auto_approve?: boolean; plan?: { question: string }[]; reuse_plan?: boolean },
  ) => request<RunDetail>(`/runs/${id}/fork`, json(body)),
  deleteRun: (id: string) => request<void>(`/runs/${id}`, { method: "DELETE" }),
};
