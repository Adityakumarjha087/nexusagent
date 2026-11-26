"""Persists run events/steps and fans events out to live subscribers."""

from __future__ import annotations

import asyncio
from typing import Any

from sqlalchemy import func, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.db.models import ResearchRun, RunEvent, RunStep, utcnow
from app.services.bus import EventBus


def serialize_event(event: RunEvent) -> dict[str, Any]:
    return {
        "seq": event.seq,
        "type": event.type,
        "agent": event.agent,
        "message": event.message,
        "data": event.data,
        "created_at": event.created_at.isoformat(),
    }


class RunRecorder:
    def __init__(
        self, run_id: str, bus: EventBus, sessionmaker: async_sessionmaker[AsyncSession]
    ) -> None:
        self.run_id = run_id
        self.bus = bus
        self.sessionmaker = sessionmaker
        self._seq: int | None = None
        self._lock = asyncio.Lock()

    async def _next_seq(self, session: AsyncSession) -> int:
        if self._seq is None:
            result = await session.exec(
                select(func.max(RunEvent.seq)).where(RunEvent.run_id == self.run_id)
            )
            self._seq = result.one() or 0
        self._seq += 1
        return self._seq

    async def emit(
        self,
        type_: str,
        *,
        agent: str | None = None,
        message: str = "",
        data: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Persist + publish an event. Sequence numbers are per run and gap-free; concurrent
        writers (API control requests vs. the worker) are reconciled by retrying on conflict."""
        async with self._lock:
            for attempt in range(8):
                async with self.sessionmaker() as session:
                    seq = await self._next_seq(session)
                    event = RunEvent(
                        run_id=self.run_id,
                        seq=seq,
                        type=type_,
                        agent=agent,
                        message=message,
                        data=data or {},
                        created_at=utcnow(),
                    )
                    session.add(event)
                    try:
                        await session.commit()
                    except IntegrityError:
                        await session.rollback()
                        self._seq = None
                        if attempt == 7:
                            raise
                        continue
                    payload = serialize_event(event)
                    break
        await self.bus.publish(self.run_id, payload)
        return payload

    async def record_step(
        self,
        *,
        agent: str,
        kind: str,
        name: str,
        model: str | None = None,
        input_tokens: int = 0,
        output_tokens: int = 0,
        cost_usd: float = 0.0,
        latency_ms: int = 0,
        ok: bool = True,
    ) -> None:
        async with self.sessionmaker() as session:
            session.add(
                RunStep(
                    run_id=self.run_id,
                    agent=agent,
                    kind=kind,
                    name=name,
                    model=model,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    cost_usd=cost_usd,
                    latency_ms=latency_ms,
                    ok=ok,
                )
            )
            if kind == "llm":
                await session.exec(
                    update(ResearchRun)
                    .where(ResearchRun.id == self.run_id)  # type: ignore[arg-type]
                    .values(
                        tokens_input=ResearchRun.tokens_input + input_tokens,
                        tokens_output=ResearchRun.tokens_output + output_tokens,
                        cost_usd=ResearchRun.cost_usd + cost_usd,
                    )
                )
            await session.commit()

    async def persist(self, **fields: Any) -> None:
        if not fields:
            return
        async with self.sessionmaker() as session:
            await session.exec(
                update(ResearchRun).where(col(ResearchRun.id) == self.run_id).values(**fields)
            )
            await session.commit()
