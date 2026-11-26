"""End-to-end sample run of every major feature against a live NexusAgent stack.

Runs inside the backend container (httpx + websockets are runtime deps):
    docker compose exec -T backend python - < scripts/smoke.py
or from the host with API_URL=http://localhost:20401.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import time
import uuid
from typing import Any

import httpx
import websockets

API = os.environ.get("API_URL", "http://localhost:8000").rstrip("/")
WS = API.replace("http", "ws", 1)
P = "/api/v1"
RESULTS: list[tuple[str, bool, str]] = []
Q = "What is the current state of solid-state batteries for electric vehicles?"


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}{' - ' + detail if detail else ''}", flush=True)


async def login(c: httpx.AsyncClient, email: str, password: str) -> dict[str, Any]:
    r = await c.post(f"{P}/auth/login", json={"email": email, "password": password})
    r.raise_for_status()
    return r.json()


def H(tok: dict[str, Any]) -> dict[str, str]:
    return {"Authorization": f"Bearer {tok['access_token']}"}


async def stream_until(rid: str, token: str, stop_statuses: set[str], *, after: int = 0,
                       on_status: Any = None, timeout: float = 120) -> tuple[list[dict[str, Any]], str]:
    events: list[dict[str, Any]] = []
    status = ""
    async with websockets.connect(f"{WS}{P}/ws/runs/{rid}?token={token}&after={after}") as ws:
        snap = json.loads(await ws.recv())
        assert snap["type"] == "snapshot"
        status = snap["run"]["status"]
        if status in stop_statuses:
            return events, status
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            msg = json.loads(await asyncio.wait_for(ws.recv(), timeout))
            if msg["type"] != "event":
                continue
            ev = msg["event"]
            events.append(ev)
            if ev["type"] == "run_status":
                status = ev["data"]["status"]
                if on_status:
                    await on_status(status, ws)
                if status in stop_statuses:
                    break
    return events, status


async def wait_status(c: httpx.AsyncClient, h: dict[str, str], rid: str, statuses: set[str], timeout: float = 120) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        run = (await c.get(f"{P}/runs/{rid}", headers=h)).json()
        if run["status"] in statuses:
            return run
        await asyncio.sleep(0.5)
    raise TimeoutError(f"run {rid} did not reach {statuses}")


async def main() -> int:
    started = time.monotonic()
    async with httpx.AsyncClient(base_url=API, timeout=60) as c:
        # 1. Health, readiness, OpenAPI, security headers
        ready = await c.get("/health/ready")
        check("readiness: database + redis", ready.status_code == 200, json.dumps(ready.json()["checks"]))
        check("OpenAPI docs served", (await c.get("/openapi.json")).status_code == 200)
        hdrs = ready.headers
        check("security headers", hdrs.get("x-frame-options") == "DENY" and hdrs.get("x-content-type-options") == "nosniff")

        # 2. Auth: seeded users, registration, refresh rotation + reuse detection, RBAC
        researcher = await login(c, "researcher@nexusagent.dev", "research123")
        admin = await login(c, "admin@nexusagent.dev", "admin12345")
        viewer = await login(c, "viewer@nexusagent.dev", "viewer12345")
        check("seeded demo users can log in", True, "admin / researcher / viewer")
        email = f"smoke-{uuid.uuid4().hex[:8]}@example.com"
        reg = await c.post(f"{P}/auth/register", json={"email": email, "password": "smoke-pass-123", "full_name": "Smoke"})
        check("register new account", reg.status_code == 201, reg.json()["user"]["role"])
        rot = await c.post(f"{P}/auth/refresh", json={"refresh_token": reg.json()["refresh_token"]})
        reuse = await c.post(f"{P}/auth/refresh", json={"refresh_token": reg.json()["refresh_token"]})
        check("refresh rotation + reuse detection", rot.status_code == 200 and reuse.status_code == 401)
        vr = await c.post(f"{P}/runs", json={"question": Q}, headers=H(viewer))
        check("RBAC: viewer cannot start runs", vr.status_code == 403)
        users = await c.get(f"{P}/users", headers=H(admin))
        check("RBAC: admin can list users", users.status_code == 200, f"{len(users.json())} users")
        seeded = (await c.get(f"{P}/runs?status=completed", headers=H(researcher))).json()
        check("seed data: completed sessions present", seeded["total"] >= 4, f"{seeded['total']} completed")

        # 3. Create run (idempotent), HITL approval with an edited plan, live WS stream
        h = H(researcher)
        key = f"smoke-{uuid.uuid4().hex}"
        body = {"question": Q, "depth": "standard"}
        r1 = await c.post(f"{P}/runs", json=body, headers={**h, "Idempotency-Key": key})
        r2 = await c.post(f"{P}/runs", json=body, headers={**h, "Idempotency-Key": key})
        rid = r1.json()["id"]
        check("idempotent create (same key -> same run)", r1.status_code == 201 and r2.status_code == 200 and r2.json()["id"] == rid)

        t0 = time.monotonic()
        approved_plan: list[str] = []

        async def approve(status: str, ws: Any) -> None:
            if status == "awaiting_approval" and not approved_plan:
                run = (await c.get(f"{P}/runs/{rid}", headers=h)).json()
                plan = [{"id": p["id"], "question": p["question"]} for p in run["plan"]]
                plan[0]["question"] = "What are the main benefits of solid-state batteries for electric vehicles?"
                approved_plan.extend(p["question"] for p in plan)
                resp = await c.post(f"{P}/runs/{rid}/approve", json={"plan": plan}, headers=h)
                check("human-in-the-loop: plan paused for approval and edited", resp.status_code == 200, f"{len(plan)} sub-questions")

        events, status = await stream_until(rid, researcher["access_token"], {"completed", "failed", "cancelled"}, on_status=approve)
        types: dict[str, int] = {}
        for e in events:
            types[e["type"]] = types.get(e["type"], 0) + 1
        seqs = [e["seq"] for e in events]
        check("live WebSocket stream", status == "completed" and seqs == sorted(set(seqs)),
              f"{len(events)} events in {time.monotonic() - t0:.1f}s: " + ", ".join(f"{k}={v}" for k, v in sorted(types.items())))
        nodes = [e["agent"] for e in events if e["type"] == "node_start"]
        check("agent graph executed with critic loop", nodes.count("researcher") >= 2 and nodes[-1] == "writer", " -> ".join(nodes))
        check("tool sandbox: deny-list + retry visible", types.get("tool_blocked", 0) > 0 or types.get("tool_retry", 0) > 0,
              f"blocked={types.get('tool_blocked', 0)} retries={types.get('tool_retry', 0)}")

        run = (await c.get(f"{P}/runs/{rid}", headers=h)).json()
        report = run["report_md"] or ""
        body_md = report.split("## Sources")[0]
        cites = sorted({int(n) for n in re.findall(r"\[(\d+)\]", body_md)})
        valid = bool(cites) and cites == list(range(1, len(run["sources"]) + 1))
        check("cited report produced", valid and run["plan"][0]["question"] == approved_plan[0],
              f"{len(report)} chars, {len(run['sources'])} sources, citations {cites}")
        print("----- report excerpt -----\n" + "\n".join(report.splitlines()[:8]) + "\n--------------------------", flush=True)

        m = (await c.get(f"{P}/runs/{rid}/metrics", headers=h)).json()
        per_agent = ", ".join(f"{a['agent']}:{a['input_tokens'] + a['output_tokens']}tok/${a['cost_usd']:.4f}/{a['node_latency_ms']}ms" for a in m["agents"])
        check("cost + latency per agent", m["total_tokens"] > 0 and len(m["agents"]) >= 4,
              f"total {m['total_tokens']} tokens, ${m['cost_usd']:.4f}, {m['latency_ms']} ms | {per_agent}")
        md = await c.get(f"{P}/runs/{rid}/export?format=md", headers=h)
        pdf = await c.get(f"{P}/runs/{rid}/export?format=pdf", headers=h)
        check("export Markdown + PDF", md.status_code == 200 and pdf.content[:4] == b"%PDF", f"md={len(md.content)}B pdf={len(pdf.content)}B")

        # 4. History: search, pagination, re-run, fork with an edited plan
        hist = (await c.get(f"{P}/runs", params={"q": "solid-state", "page_size": 2}, headers=h)).json()
        check("session history search + pagination", hist["total"] >= 2 and len(hist["items"]) == 2, f"{hist['total']} matches")
        rerun = (await c.post(f"{P}/runs/{rid}/rerun", params={"auto_approve": "true"}, headers=h)).json()
        fork = (await c.post(f"{P}/runs/{rid}/fork", json={"depth": "quick", "auto_approve": True,
                                                            "plan": [{"question": "What are the key risks of solid-state batteries?"}]}, headers=h)).json()
        rerun_done = await wait_status(c, h, rerun["id"], {"completed", "failed"})
        fork_done = await wait_status(c, h, fork["id"], {"completed", "failed"})
        check("re-run session", rerun_done["status"] == "completed" and rerun_done["parent_kind"] == "rerun")
        check("fork session with edited plan", fork_done["status"] == "completed" and fork_done["plan"][0]["question"].startswith("What are the key risks"))

        # 5. Mid-run redirect + graceful stop
        live = (await c.post(f"{P}/runs", json={"question": "What are the benefits and risks of AI agents in the enterprise?", "depth": "deep", "auto_approve": True}, headers=h)).json()
        await wait_status(c, h, live["id"], {"running"})
        await c.post(f"{P}/runs/{live['id']}/redirect", json={"message": "Focus on security risks"}, headers=h)
        await asyncio.sleep(3)
        await c.post(f"{P}/runs/{live['id']}/stop", headers=h)
        stopped = await wait_status(c, h, live["id"], {"completed", "failed", "cancelled"})
        redirected = any("security risks" in p["question"].lower() for p in stopped["plan"])
        check("redirect mid-run re-plans", redirected, f"guidance={stopped['guidance']}")
        check("stop mid-run writes partial report", stopped["status"] == "completed" and stopped["stopped_early"])

        # 6. Cancel, token budget exhaustion
        cancel_run = (await c.post(f"{P}/runs", json={"question": Q}, headers=h)).json()
        await wait_status(c, h, cancel_run["id"], {"awaiting_approval"})
        cr = await c.post(f"{P}/runs/{cancel_run['id']}/cancel", headers=h)
        check("cancel while awaiting approval", cr.json().get("status") == "cancelled")
        budget = (await c.post(f"{P}/runs", json={"question": Q, "depth": "deep", "token_budget": 3000, "auto_approve": True}, headers=h)).json()
        b = await wait_status(c, h, budget["id"], {"completed", "failed"})
        check("token budget stops run gracefully", b["status"] == "completed" and b["budget_exhausted"] and "token budget" in (b["report_md"] or "").lower(),
              f"{b['tokens_input'] + b['tokens_output']} / {b['token_budget']} tokens")

        # 7. Robustness: invalid ids, validation, rate limiting
        bad = await c.get(f"{P}/runs/' OR 1=1 --", headers=h)
        check("invalid id -> 404 (no 500)", bad.status_code == 404)
        val = await c.post(f"{P}/runs", json={"question": "   "}, headers=h)
        check("validation errors are clean 422", val.status_code == 422 and val.json()["error"]["code"] == "validation_error")
        codes = [(await c.post(f"{P}/auth/login", json={"email": "nobody@example.com", "password": "wrong"})).status_code for _ in range(12)]
        check("rate limiting on auth", 429 in codes, f"first={codes[0]} last={codes[-1]}")

    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"\nSMOKE SUMMARY: {passed}/{len(RESULTS)} checks passed in {time.monotonic() - started:.1f}s", flush=True)
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
