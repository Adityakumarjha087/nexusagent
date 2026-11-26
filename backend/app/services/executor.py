"""Run executors: inline asyncio tasks (dev/tests) or arq background workers (production)."""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from typing import Any

from arq import ArqRedis, create_pool
from arq.connections import RedisSettings

from app.services.container import Container
from app.services.runner import RunService


class Executor(ABC):
    @abstractmethod
    async def start(self, run_id: str) -> None: ...

    @abstractmethod
    async def resume(self, run_id: str, plan: list[dict[str, Any]] | None) -> None: ...

    async def aclose(self) -> None:  # pragma: no cover - default no-op
        return None


class InlineExecutor(Executor):
    def __init__(self, container: Container) -> None:
        self.service = RunService(container)
        self._tasks: set[asyncio.Task[None]] = set()

    def _spawn(self, coro: Any) -> None:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def start(self, run_id: str) -> None:
        self._spawn(self.service.start(run_id))

    async def resume(self, run_id: str, plan: list[dict[str, Any]] | None) -> None:
        self._spawn(self.service.resume(run_id, plan))

    async def drain(self) -> None:
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    async def aclose(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*list(self._tasks), return_exceptions=True)


class ArqExecutor(Executor):
    def __init__(self, pool: ArqRedis) -> None:
        self.pool = pool

    @classmethod
    async def create(cls, redis_url: str) -> ArqExecutor:
        return cls(await create_pool(RedisSettings.from_dsn(redis_url)))

    async def start(self, run_id: str) -> None:
        await self.pool.enqueue_job("run_start", run_id, _job_id=f"start:{run_id}")

    async def resume(self, run_id: str, plan: list[dict[str, Any]] | None) -> None:
        await self.pool.enqueue_job("run_resume", run_id, plan)

    async def aclose(self) -> None:
        await self.pool.aclose()


async def build_executor(container: Container) -> Executor:
    settings = container.settings
    if settings.executor == "arq":
        if not settings.redis_url:
            raise ValueError("EXECUTOR=arq requires REDIS_URL")
        return await ArqExecutor.create(settings.redis_url)
    return InlineExecutor(container)
