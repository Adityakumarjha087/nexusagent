"""Seed demo users and completed research sessions (runs the real graph with offline providers).

Usage: python -m app.seed   (idempotent: skips if the demo admin already exists)
"""

from __future__ import annotations

import asyncio

from sqlmodel import select

from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.core.security import hash_password
from app.db.models import Depth, ResearchRun, Role, RunStatus, User
from app.db.session import create_all, dispose_engine, get_sessionmaker
from app.services.container import build_container, set_container
from app.services.runner import RunService

log = get_logger(__name__)

DEMO_USERS = [
    ("admin@nexusagent.dev", "Admin Demo", Role.ADMIN, "admin12345"),
    ("researcher@nexusagent.dev", "Riley Researcher", Role.RESEARCHER, "research123"),
    ("viewer@nexusagent.dev", "Vic Viewer", Role.VIEWER, "viewer12345"),
]

DEMO_RUNS = [
    ("What is the current state of solid-state batteries for electric vehicles?", Depth.STANDARD),
    ("What are the benefits and risks of AI agents in the enterprise?", Depth.DEEP),
    ("How does remote work affect employee productivity?", Depth.QUICK),
    ("What is the outlook for direct air capture of carbon dioxide?", Depth.STANDARD),
]


async def seed() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    if settings.is_sqlite:
        await create_all()
    sessionmaker = get_sessionmaker()
    async with sessionmaker() as session:
        existing = await session.exec(select(User).where(User.email == DEMO_USERS[0][0]))
        if existing.first() is not None:
            log.info("seed_skipped", reason="demo data already present")
            return
        users = {}
        for email, name, role, password in DEMO_USERS:
            user = User(
                email=email, full_name=name, role=role, hashed_password=hash_password(password)
            )
            session.add(user)
            users[role] = user
        await session.commit()
        runs = []
        for question, depth in DEMO_RUNS:
            run = ResearchRun(
                owner_id=users[Role.RESEARCHER].id,
                question=question,
                title=question,
                depth=depth,
                auto_approve=True,
                token_budget=settings.default_token_budget,
            )
            session.add(run)
            runs.append(run)
        await session.commit()
        run_ids = [r.id for r in runs]

    container = await build_container(
        settings.model_copy(update={"fake_llm_latency_ms": 0, "fake_tool_latency_ms": 0})
    )
    set_container(container)
    service = RunService(container)
    try:
        for run_id in run_ids:
            await service.start(run_id)
    finally:
        await container.aclose()
    async with sessionmaker() as session:
        rows = await session.exec(
            select(ResearchRun).where(ResearchRun.status == RunStatus.COMPLETED)
        )
        log.info("seed_complete", users=len(DEMO_USERS), completed_runs=len(rows.all()))


def main() -> None:
    async def _run() -> None:
        try:
            await seed()
        finally:
            await dispose_engine()

    asyncio.run(_run())


if __name__ == "__main__":
    main()
