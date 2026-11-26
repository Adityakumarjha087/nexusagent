"""Pub/sub for live run events and a control channel for mid-run commands.

In-memory implementations serve tests / single-process dev; Redis implementations let the
API (WebSocket fan-out) and the arq worker (graph execution) live in different processes.
"""

from __future__ import annotations

import asyncio
import json
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from redis.asyncio import Redis

CHANNEL = "nexusagent:run:{run_id}:events"
CONTROL_KEY = "nexusagent:run:{run_id}:control"


class EventBus(ABC):
    @abstractmethod
    async def publish(self, run_id: str, event: dict[str, Any]) -> None: ...

    @abstractmethod
    def subscribe(self, run_id: str) -> Any:
        """Async context manager yielding an async iterator of events."""


class InMemoryEventBus(EventBus):
    def __init__(self) -> None:
        self._subs: dict[str, set[asyncio.Queue[dict[str, Any]]]] = {}

    async def publish(self, run_id: str, event: dict[str, Any]) -> None:
        for queue in list(self._subs.get(run_id, ())):
            queue.put_nowait(event)

    @asynccontextmanager
    async def subscribe(self, run_id: str) -> AsyncIterator[AsyncIterator[dict[str, Any]]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._subs.setdefault(run_id, set()).add(queue)

        async def iterator() -> AsyncIterator[dict[str, Any]]:
            while True:
                yield await queue.get()

        try:
            yield iterator()
        finally:
            self._subs.get(run_id, set()).discard(queue)


class RedisEventBus(EventBus):
    def __init__(self, redis: Redis) -> None:
        self.redis = redis

    async def publish(self, run_id: str, event: dict[str, Any]) -> None:
        await self.redis.publish(CHANNEL.format(run_id=run_id), json.dumps(event, default=str))

    @asynccontextmanager
    async def subscribe(self, run_id: str) -> AsyncIterator[AsyncIterator[dict[str, Any]]]:
        pubsub = self.redis.pubsub()
        await pubsub.subscribe(CHANNEL.format(run_id=run_id))

        async def iterator() -> AsyncIterator[dict[str, Any]]:
            while True:
                msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                if msg and msg.get("type") == "message":
                    yield json.loads(msg["data"])

        try:
            yield iterator()
        finally:
            await pubsub.unsubscribe()
            await pubsub.aclose()  # type: ignore[no-untyped-call]


class ControlChannel(ABC):
    @abstractmethod
    async def send(self, run_id: str, command: dict[str, Any]) -> None: ...

    @abstractmethod
    async def drain(self, run_id: str) -> list[dict[str, Any]]: ...


class InMemoryControlChannel(ControlChannel):
    def __init__(self) -> None:
        self._queues: dict[str, list[dict[str, Any]]] = {}

    async def send(self, run_id: str, command: dict[str, Any]) -> None:
        self._queues.setdefault(run_id, []).append(command)

    async def drain(self, run_id: str) -> list[dict[str, Any]]:
        return self._queues.pop(run_id, [])


class RedisControlChannel(ControlChannel):
    def __init__(self, redis: Redis) -> None:
        self.redis = redis

    async def send(self, run_id: str, command: dict[str, Any]) -> None:
        key = CONTROL_KEY.format(run_id=run_id)
        await self.redis.rpush(key, json.dumps(command))  # type: ignore[misc]
        await self.redis.expire(key, 86400)

    async def drain(self, run_id: str) -> list[dict[str, Any]]:
        key = CONTROL_KEY.format(run_id=run_id)
        async with self.redis.pipeline(transaction=True) as pipe:
            pipe.lrange(key, 0, -1)
            pipe.delete(key)
            items, _ = await pipe.execute()
        return [json.loads(i) for i in items]
