import { afterEach, describe, expect, it, vi } from "vitest";

import { api, ApiError, request, tokenStore } from "./api";

const jsonResponse = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

describe("api client", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    tokenStore.set(null);
  });

  it("attaches the bearer token and parses JSON", async () => {
    tokenStore.set({ access_token: "acc", refresh_token: "ref", token_type: "bearer", expires_in: 900 });
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(jsonResponse(200, { id: "u1" }));
    await expect(api.me()).resolves.toEqual({ id: "u1" });
    const headers = fetchMock.mock.calls[0][1]?.headers as Headers;
    expect(headers.get("Authorization")).toBe("Bearer acc");
  });

  it("refreshes once on 401 and retries the request", async () => {
    tokenStore.set({ access_token: "old", refresh_token: "ref", token_type: "bearer", expires_in: 900 });
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(jsonResponse(401, { error: { code: "unauthorized", message: "Token expired" } }))
      .mockResolvedValueOnce(jsonResponse(200, { access_token: "new", refresh_token: "ref2", token_type: "bearer", expires_in: 900 }))
      .mockResolvedValueOnce(jsonResponse(200, { ok: true }));
    await expect(request("/runs")).resolves.toEqual({ ok: true });
    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(tokenStore.load()?.access_token).toBe("new");
  });

  it("raises structured ApiErrors and clears tokens when refresh fails", async () => {
    tokenStore.set({ access_token: "old", refresh_token: "bad", token_type: "bearer", expires_in: 900 });
    vi.spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(jsonResponse(401, { error: { code: "unauthorized", message: "expired" } }))
      .mockResolvedValueOnce(jsonResponse(401, { error: { code: "unauthorized", message: "bad refresh" } }));
    await expect(request("/runs")).rejects.toMatchObject({ status: 401, code: "unauthorized" });
    expect(tokenStore.load()).toBeNull();
  });

  it("maps network failures to a friendly error", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("fetch failed"));
    const err = await request("/runs").catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).code).toBe("network_error");
  });
});
