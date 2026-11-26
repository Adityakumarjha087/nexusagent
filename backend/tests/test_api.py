from __future__ import annotations

import httpx

from app.core.ratelimit import limiter
from app.services.container import Container
from app.services.executor import InlineExecutor
from tests.conftest import auth, register, set_role

QUESTION = "What is the current state of solid-state batteries for electric vehicles?"


async def drain(container: Container) -> None:
    assert isinstance(container.executor, InlineExecutor)
    await container.executor.drain()


async def test_health_endpoints(client: httpx.AsyncClient):
    assert (await client.get("/health")).json()["status"] == "ok"
    ready = await client.get("/api/v1/health/ready")
    assert ready.status_code == 200
    assert ready.json()["checks"]["database"] == "ok"
    assert ready.json()["checks"]["providers"]["llm"] == "fake"
    assert "X-Request-ID" in ready.headers
    assert (await client.get("/openapi.json")).json()["info"]["title"] == "NexusAgent API"


async def test_auth_flow_with_refresh_rotation(client: httpx.AsyncClient):
    tokens = await register(client)
    assert tokens["user"]["role"] == "researcher"
    dup = await client.post(
        "/api/v1/auth/register", json={"email": "user@example.com", "password": "password123"}
    )
    assert dup.status_code == 409 and dup.json()["error"]["code"] == "conflict"

    bad = await client.post(
        "/api/v1/auth/login", json={"email": "user@example.com", "password": "wrong-pass"}
    )
    assert bad.status_code == 401
    login = await client.post(
        "/api/v1/auth/login", json={"email": "USER@example.com", "password": "password123"}
    )
    assert login.status_code == 200

    me = await client.get("/api/v1/auth/me", headers=auth(tokens))
    assert me.json()["email"] == "user@example.com"
    assert (await client.get("/api/v1/auth/me")).status_code == 401
    assert (
        await client.get("/api/v1/auth/me", headers={"Authorization": "Bearer garbage"})
    ).status_code == 401
    # refresh token cannot be used as access token
    assert (
        await client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {tokens['refresh_token']}"}
        )
    ).status_code == 401

    rotated = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
    )
    assert rotated.status_code == 200
    new = rotated.json()
    assert new["refresh_token"] != tokens["refresh_token"]
    # reuse of the old (rotated) token is detected and revokes the family
    reuse = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
    )
    assert reuse.status_code == 401
    assert (
        await client.post("/api/v1/auth/refresh", json={"refresh_token": new["refresh_token"]})
    ).status_code == 401

    fresh = login.json()
    assert (
        await client.post("/api/v1/auth/logout", json={"refresh_token": fresh["refresh_token"]})
    ).status_code == 204
    assert (
        await client.post("/api/v1/auth/refresh", json={"refresh_token": fresh["refresh_token"]})
    ).status_code == 401


async def test_validation_error_envelope(client: httpx.AsyncClient):
    tokens = await register(client)
    resp = await client.post("/api/v1/runs", json={"question": "short"}, headers=auth(tokens))
    assert resp.status_code == 422
    body = resp.json()["error"]
    assert body["code"] == "validation_error" and body["details"][0]["loc"][-1] == "question"
    resp = await client.post(
        "/api/v1/auth/register", json={"email": "not-an-email", "password": "x"}
    )
    assert resp.status_code == 422


async def test_run_lifecycle_with_approval(client: httpx.AsyncClient, container: Container):
    tokens = await register(client)
    h = auth(tokens)
    created = await client.post(
        "/api/v1/runs", json={"question": QUESTION, "depth": "quick"}, headers=h
    )
    assert created.status_code == 201, created.text
    run_id = created.json()["id"]
    await drain(container)

    run = (await client.get(f"/api/v1/runs/{run_id}", headers=h)).json()
    assert run["status"] == "awaiting_approval" and len(run["plan"]) == 2
    assert (await client.post(f"/api/v1/runs/{run_id}/stop", headers=h)).status_code == 409

    plan = [{"question": p["question"], "id": p["id"]} for p in run["plan"]]
    plan[0]["question"] = (
        "What are the main benefits of solid-state batteries for electric vehicles?"
    )
    approved = await client.post(f"/api/v1/runs/{run_id}/approve", json={"plan": plan}, headers=h)
    assert approved.status_code == 200
    await drain(container)

    run = (await client.get(f"/api/v1/runs/{run_id}", headers=h)).json()
    assert run["status"] == "completed", run["error"]
    assert run["plan"][0]["question"].startswith("What are the main benefits")
    assert "## Sources" in run["report_md"]
    assert (
        await client.post(f"/api/v1/runs/{run_id}/approve", json={}, headers=h)
    ).status_code == 409

    evs = (await client.get(f"/api/v1/runs/{run_id}/events", headers=h)).json()
    assert evs[0]["seq"] == 1 and any(e["type"] == "report" for e in evs)
    later = (
        await client.get(f"/api/v1/runs/{run_id}/events?after={evs[-5]['seq']}", headers=h)
    ).json()
    assert len(later) == 4

    metrics = (await client.get(f"/api/v1/runs/{run_id}/metrics", headers=h)).json()
    names = [a["agent"] for a in metrics["agents"]]
    assert names[0] == "planner" and "writer" in names
    researcher = next(a for a in metrics["agents"] if a["agent"] == "researcher")
    assert researcher["tool_calls"] > 0 and researcher["llm_calls"] > 0
    assert metrics["total_tokens"] == sum(
        a["input_tokens"] + a["output_tokens"] for a in metrics["agents"]
    )

    md = await client.get(f"/api/v1/runs/{run_id}/export?format=md", headers=h)
    assert md.status_code == 200 and md.headers["content-type"].startswith("text/markdown")
    assert "attachment" in md.headers["content-disposition"]
    pdf = await client.get(f"/api/v1/runs/{run_id}/export?format=pdf", headers=h)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert (
        await client.get(f"/api/v1/runs/{run_id}/export?format=doc", headers=h)
    ).status_code == 422


async def test_history_rerun_fork_and_delete(client: httpx.AsyncClient, container: Container):
    h = auth(await register(client))
    first = (
        await client.post(
            "/api/v1/runs",
            json={"question": QUESTION, "depth": "quick", "auto_approve": True},
            headers=h,
        )
    ).json()
    await client.post(
        "/api/v1/runs",
        json={
            "question": "How does remote work affect productivity?",
            "depth": "quick",
            "auto_approve": True,
        },
        headers=h,
    )
    await drain(container)

    page = (await client.get("/api/v1/runs", headers=h)).json()
    assert page["total"] == 2 and page["items"][0]["question"].startswith("How does remote")
    assert (await client.get("/api/v1/runs?q=solid-state", headers=h)).json()["total"] == 1
    assert (await client.get("/api/v1/runs?status=completed&page_size=1", headers=h)).json()[
        "total"
    ] == 2
    assert (await client.get("/api/v1/runs?status=failed", headers=h)).json()["total"] == 0

    rerun = (await client.post(f"/api/v1/runs/{first['id']}/rerun", headers=h)).json()
    assert rerun["parent_id"] == first["id"] and rerun["parent_kind"] == "rerun"
    fork_plan = [
        {"question": "What are the key risks of solid-state batteries for electric vehicles?"}
    ]
    fork = (
        await client.post(
            f"/api/v1/runs/{first['id']}/fork",
            json={"plan": fork_plan, "depth": "standard", "auto_approve": True},
            headers=h,
        )
    ).json()
    assert fork["parent_kind"] == "fork" and fork["depth"] == "standard"
    await drain(container)
    forked = (await client.get(f"/api/v1/runs/{fork['id']}", headers=h)).json()
    assert forked["status"] == "completed"
    assert [p["question"] for p in forked["plan"]] == [fork_plan[0]["question"]]
    assert (await client.get(f"/api/v1/runs/{rerun['id']}", headers=h)).json()[
        "status"
    ] == "completed"

    assert (await client.delete(f"/api/v1/runs/{first['id']}", headers=h)).status_code == 204
    assert (await client.get(f"/api/v1/runs/{first['id']}", headers=h)).status_code == 404


async def test_cancel_and_redirect_while_awaiting_approval(
    client: httpx.AsyncClient, container: Container
):
    h = auth(await register(client))
    run = (await client.post("/api/v1/runs", json={"question": QUESTION}, headers=h)).json()
    await drain(container)
    redirect = await client.post(
        f"/api/v1/runs/{run['id']}/redirect", json={"message": "Focus on cost"}, headers=h
    )
    assert redirect.status_code == 202 and redirect.json()["status"] == "queued"
    assert (await client.post(f"/api/v1/runs/{run['id']}/cancel", headers=h)).json()[
        "status"
    ] == "cancelled"
    detail = (await client.get(f"/api/v1/runs/{run['id']}", headers=h)).json()
    assert detail["status"] == "cancelled" and detail["guidance"] == ["Focus on cost"]
    assert (await client.post(f"/api/v1/runs/{run['id']}/cancel", headers=h)).status_code == 409
    assert (
        await client.post(
            f"/api/v1/runs/{run['id']}/redirect", json={"message": "x" * 5}, headers=h
        )
    ).status_code == 409
    assert (await client.get(f"/api/v1/runs/{run['id']}/export", headers=h)).status_code == 404


async def test_mid_run_controls_are_queued(client: httpx.AsyncClient, container: Container):
    h = auth(await register(client))
    run = (
        await client.post(
            "/api/v1/runs", json={"question": QUESTION, "auto_approve": True}, headers=h
        )
    ).json()
    # executor has not run yet (task scheduled); status is queued -> controls go to the channel
    assert (
        await client.post(
            f"/api/v1/runs/{run['id']}/redirect", json={"message": "Focus on cost"}, headers=h
        )
    ).status_code == 202
    assert (await client.post(f"/api/v1/runs/{run['id']}/stop", headers=h)).status_code == 202
    await drain(container)
    detail = (await client.get(f"/api/v1/runs/{run['id']}", headers=h)).json()
    assert detail["status"] == "completed" and detail["stopped_early"] is True


async def test_rbac_and_ownership(client: httpx.AsyncClient, container: Container):
    owner = auth(await register(client, "owner@example.com"))
    other = auth(await register(client, "other@example.com"))
    viewer_tokens = await register(client, "viewer@example.com")
    await set_role("viewer@example.com", "viewer")
    admin_tokens = await register(client, "admin@example.com")
    await set_role("admin@example.com", "admin")
    viewer, admin = auth(viewer_tokens), auth(admin_tokens)

    run = (
        await client.post(
            "/api/v1/runs",
            json={"question": QUESTION, "depth": "quick", "auto_approve": True},
            headers=owner,
        )
    ).json()
    await drain(container)
    assert (await client.get(f"/api/v1/runs/{run['id']}", headers=other)).status_code == 404
    assert (await client.get("/api/v1/runs", headers=other)).json()["total"] == 0
    assert (await client.get(f"/api/v1/runs/{run['id']}", headers=viewer)).status_code == 200
    assert (await client.get("/api/v1/runs", headers=viewer)).json()["total"] == 1
    assert (
        await client.post("/api/v1/runs", json={"question": QUESTION}, headers=viewer)
    ).status_code == 403
    assert (await client.delete(f"/api/v1/runs/{run['id']}", headers=viewer)).status_code == 403
    assert (await client.get("/api/v1/users", headers=owner)).status_code == 403

    users = (await client.get("/api/v1/users", headers=admin)).json()
    assert len(users) == 4
    target = next(u for u in users if u["email"] == "other@example.com")
    updated = await client.patch(
        f"/api/v1/users/{target['id']}/role", json={"role": "viewer"}, headers=admin
    )
    assert updated.json()["role"] == "viewer"
    assert (
        await client.patch("/api/v1/users/nope/role", json={"role": "viewer"}, headers=admin)
    ).status_code == 404
    assert (await client.delete(f"/api/v1/runs/{run['id']}", headers=admin)).status_code == 204


async def test_graph_topology_endpoint(client: httpx.AsyncClient):
    topo = (await client.get("/api/v1/runs/graph")).json()
    assert {n["id"] for n in topo["nodes"]} == {
        "planner",
        "human_review",
        "researcher",
        "critic",
        "writer",
    }
    assert topo["depths"]["deep"]["max_critic_loops"] == 2


async def test_rate_limiting(client: httpx.AsyncClient):
    limiter.enabled = True
    limiter.reset()
    try:
        codes = [
            (
                await client.post(
                    "/api/v1/auth/login", json={"email": "a@example.com", "password": "x"}
                )
            ).status_code
            for _ in range(12)
        ]
    finally:
        limiter.enabled = False
    assert codes[0] == 401 and codes[-1] == 429
