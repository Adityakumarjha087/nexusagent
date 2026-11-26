"""Operational maintenance: fail runs orphaned by a crashed/restarted worker."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import func
from sqlmodel import col, select

from app.core.logging import get_logger
from app.db.models import ResearchRun, RunEvent, RunStatus, utcnow
from app.db.session import get_sessionmaker
from app.services.bus import EventBus
from app.services.recorder import RunRecorder

log = get_logger(__name__)
STUCK_STATUSES = (RunStatus.QUEUED, RunStatus.PLANNING, RunStatus.RUNNING)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


async def reap_stale_runs(
    bus: EventBus, stale_minutes: int, *, now: datetime | None = None
) -> list[str]:
    """Mark runs with no activity for `stale_minutes` as failed. Returns the reaped run ids."""
    cutoff = (now or datetime.now(UTC)) - timedelta(minutes=stale_minutes)
    sessionmaker = get_sessionmaker()
    async with sessionmaker() as session:
        last_event = (
            select(RunEvent.run_id, func.max(RunEvent.created_at).label("last_at"))
            .group_by(col(RunEvent.run_id))
            .subquery()
        )
        rows = await session.exec(
            select(ResearchRun, last_event.c.last_at)
            .join(last_event, last_event.c.run_id == ResearchRun.id, isouter=True)
            .where(col(ResearchRun.status).in_(STUCK_STATUSES))
        )
        stale = [
            run
            for run, last_at in rows.all()
            if _aware(last_at or run.started_at or run.created_at) < cutoff
        ]
        for run in stale:
            run.status = RunStatus.FAILED
            run.error = (
                f"Run interrupted: no progress for {stale_minutes} minutes "
                "(worker restart or crash). "
                "Re-run or fork the session to try again."
            )
            run.completed_at = utcnow()
            session.add(run)
        await session.commit()
    for run in stale:
        await RunRecorder(run.id, bus, sessionmaker).emit(
            "run_status",
            message=run.error or "Run failed",
            data={"status": "failed", "reaped": True},
        )
    if stale:
        log.warning("stale_runs_reaped", count=len(stale), run_ids=[r.id for r in stale])
    return [r.id for r in stale]
