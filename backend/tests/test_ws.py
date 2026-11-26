"""WebSocket streaming test (sync TestClient drives the app and inline executor)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.core.config import get_settings
from app.main import create_app

QUESTION = "What is the current state of solid-state batteries for electric vehicles?"


@pytest.fixture
def sync_client():
    app = create_app()
    with TestClient(app) as tc:
        yield tc


def _token(tc: TestClient, email: str = "ws@example.com") -> str:
    resp = tc.post("/api/v1/auth/register", json={"email": email, "password": "password123"})
    assert resp.status_code == 201
    return resp.json()["access_token"]


def test_websocket_streams_snapshot_backlog_and_live_events(sync_client: TestClient):
    settings = get_settings()
    token = _token(sync_client)
    h = {"Authorization": f"Bearer {token}"}
    run = sync_client.post(
        "/api/v1/runs", json={"question": QUESTION, "depth": "quick"}, headers=h
    ).json()
    with sync_client.websocket_connect(
        f"{settings.api_prefix}/ws/runs/{run['id']}?token={token}"
    ) as ws:
        first = ws.receive_json()
        assert first["type"] == "snapshot" and first["run"]["id"] == run["id"]
        ws.send_json({"action": "ping"})
        seen_types: list[str] = []
        statuses: list[str] = []
        while "awaiting_approval" not in statuses:
            msg = ws.receive_json()
            if msg["type"] == "pong":
                seen_types.append("pong")
                continue
            ev = msg["event"]
            seen_types.append(ev["type"])
            if ev["type"] == "run_status":
                statuses.append(ev["data"]["status"])
        assert "pong" in seen_types and "plan" in seen_types

        ws.send_json({"action": "stop"})
        err = ws.receive_json()
        assert err["type"] == "error"  # cannot stop while awaiting approval
        ws.send_json({"action": "bogus"})
        assert ws.receive_json()["type"] == "error"

        assert (
            sync_client.post(f"/api/v1/runs/{run['id']}/approve", json={}, headers=h).status_code
            == 200
        )
        seqs: list[int] = []
        while statuses[-1] != "completed":
            msg = ws.receive_json()
            if msg["type"] != "event":
                continue
            ev = msg["event"]
            seqs.append(ev["seq"])
            if ev["type"] == "run_status":
                statuses.append(ev["data"]["status"])
        assert seqs == sorted(seqs) and len(seqs) == len(set(seqs))
        assert statuses[-2:] == ["running", "completed"]

    # reconnect with ?after= only replays newer events
    with sync_client.websocket_connect(
        f"{settings.api_prefix}/ws/runs/{run['id']}?token={token}&after={seqs[-1] - 2}"
    ) as ws:
        assert ws.receive_json()["type"] == "snapshot"
        replay = [ws.receive_json()["event"]["seq"] for _ in range(2)]
        assert replay == [seqs[-2], seqs[-1]]


def test_websocket_rejects_bad_token_and_foreign_runs(sync_client: TestClient):
    prefix = get_settings().api_prefix
    with pytest.raises(WebSocketDisconnect) as exc:
        with sync_client.websocket_connect(f"{prefix}/ws/runs/abc?token=bad") as ws:
            ws.receive_json()
    assert exc.value.code == 4401
    token = _token(sync_client, "x@example.com")
    with pytest.raises(WebSocketDisconnect) as exc:
        with sync_client.websocket_connect(f"{prefix}/ws/runs/missing?token={token}") as ws:
            ws.receive_json()
    assert exc.value.code == 4404


def test_websocket_disconnect_and_resume_mid_run_loses_no_events(sync_client: TestClient):
    prefix = get_settings().api_prefix
    token = _token(sync_client, "reconnect@example.com")
    h = {"Authorization": f"Bearer {token}"}
    run = sync_client.post(
        "/api/v1/runs",
        json={"question": QUESTION, "depth": "standard", "auto_approve": True},
        headers=h,
    ).json()
    seen: list[int] = []
    # First connection: read a handful of events, then drop the socket mid-run.
    with sync_client.websocket_connect(f"{prefix}/ws/runs/{run['id']}?token={token}") as ws:
        assert ws.receive_json()["type"] == "snapshot"
        while len(seen) < 8:
            msg = ws.receive_json()
            if msg["type"] == "event":
                seen.append(msg["event"]["seq"])
    # Client-side: an unrecognised message on a fresh socket must not kill the stream.
    done = False
    while not done:
        with sync_client.websocket_connect(
            f"{prefix}/ws/runs/{run['id']}?token={token}&after={seen[-1]}"
        ) as ws:
            assert ws.receive_json()["type"] == "snapshot"
            for _ in range(15):
                msg = ws.receive_json()
                if msg["type"] != "event":
                    continue
                seen.append(msg["event"]["seq"])
                if (
                    msg["event"]["type"] == "run_status"
                    and msg["event"]["data"]["status"] == "completed"
                ):
                    done = True
                    break
    assert seen == list(range(1, len(seen) + 1)), "events must be contiguous across reconnects"
    final = sync_client.get(f"/api/v1/runs/{run['id']}", headers=h).json()
    assert final["status"] == "completed"
