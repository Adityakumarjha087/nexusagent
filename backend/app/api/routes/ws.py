"""WebSocket live stream: snapshot + event backlog, then live events; accepts control commands."""

from __future__ import annotations

import asyncio
import contextlib
from typing import Any

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
from sqlmodel import col, select

from app.api.deps import can_write, load_run, user_from_token
from app.core.errors import AppError
from app.core.logging import get_logger
from app.db.models import RunEvent, RunStatus
from app.db.session import get_sessionmaker
from app.schemas.runs import RunDetail
from app.services.container import get_container
from app.services.recorder import serialize_event

router = APIRouter()
log = get_logger(__name__)


@router.websocket("/ws/runs/{run_id}")
async def run_stream(
    websocket: WebSocket, run_id: str, token: str = Query(...), after: int = Query(default=0, ge=0)
) -> None:
    container = get_container()
    async with get_sessionmaker()() as session:
        try:
            user = await user_from_token(session, token)
            run = await load_run(session, run_id, user)
        except AppError as exc:
            await websocket.close(code=4401 if exc.status_code == 401 else 4404, reason=exc.message)
            return
    writable = can_write(user, run)
    await websocket.accept()

    async with container.bus.subscribe(run_id) as live:
        async with get_sessionmaker()() as session:
            run = await load_run(session, run_id, user)
            rows = await session.exec(
                select(RunEvent)
                .where(RunEvent.run_id == run_id, RunEvent.seq > after)
                .order_by(col(RunEvent.seq))
            )
            backlog = [serialize_event(e) for e in rows.all()]
        await websocket.send_json(
            {"type": "snapshot", "run": RunDetail.model_validate(run).model_dump(mode="json")}
        )
        last_seq = after
        for event in backlog:
            await websocket.send_json({"type": "event", "event": event})
            last_seq = event["seq"]

        async def forward() -> None:
            nonlocal last_seq
            async for event in live:
                if event["seq"] <= last_seq:
                    continue
                last_seq = event["seq"]
                await websocket.send_json({"type": "event", "event": event})

        async def receive() -> None:
            while True:
                message: dict[str, Any] = await websocket.receive_json()
                action = message.get("action")
                if action == "ping":
                    await websocket.send_json({"type": "pong"})
                elif action in ("stop", "cancel", "redirect"):
                    if not writable:
                        await websocket.send_json({"type": "error", "message": "Read-only access"})
                        continue
                    async with get_sessionmaker()() as session:
                        current = await load_run(session, run_id, user)
                    if current.status not in (RunStatus.PLANNING, RunStatus.RUNNING):
                        await websocket.send_json(
                            {"type": "error", "message": f"Run is {current.status.value}"}
                        )
                        continue
                    command = {"action": action}
                    if action == "redirect":
                        text = str(message.get("message", "")).strip()[:500]
                        if len(text) < 3:
                            await websocket.send_json(
                                {"type": "error", "message": "Redirect message too short"}
                            )
                            continue
                        command["message"] = text
                    await container.control.send(run_id, command)
                    await websocket.send_json({"type": "ack", "action": action})
                else:
                    await websocket.send_json(
                        {"type": "error", "message": f"Unknown action '{action}'"}
                    )

        tasks = [asyncio.create_task(forward()), asyncio.create_task(receive())]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_EXCEPTION)
            for task in done:
                error = task.exception()
                if error and not isinstance(error, WebSocketDisconnect):
                    log.warning("websocket_error", run_id=run_id, error=str(error))
        finally:
            for task in tasks:
                task.cancel()
            for task in tasks:
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
