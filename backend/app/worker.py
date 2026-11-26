"""arq worker entrypoint: `arq app.worker.WorkerSettings`."""

from __future__ import annotations

from typing import Any, ClassVar

from arq.connections import RedisSettings

from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.db.session import dispose_engine
from app.services.container import build_container, set_container
from app.services.runner import RunService

log = get_logger(__name__)


async def startup(ctx: dict[str, Any]) -> None:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    container = await build_container(settings)
    set_container(container)
    ctx["container"] = container
    ctx["service"] = RunService(container)
    log.info("worker_started", llm=settings.llm_provider, search=settings.search_provider)


async def shutdown(ctx: dict[str, Any]) -> None:
    await ctx["container"].aclose()
    await dispose_engine()


async def run_start(ctx: dict[str, Any], run_id: str) -> None:
    await ctx["service"].start(run_id)


async def run_resume(ctx: dict[str, Any], run_id: str, plan: list[dict[str, Any]] | None) -> None:
    await ctx["service"].resume(run_id, plan)


class WorkerSettings:
    functions: ClassVar[list[Any]] = [run_start, run_resume]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url or "redis://localhost:6379")
    max_jobs = 10
    job_timeout = 1800
    keep_result = 3600
