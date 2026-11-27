"""Dependency container: builds long-lived infrastructure once per process."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from redis.asyncio import Redis

from app.core.config import Settings
from app.core.logging import get_logger
from app.db.session import get_engine
from app.llm.base import LLMProvider
from app.llm.factory import build_llm
from app.memory.store import InMemoryStore, MemoryStore, PgVectorStore
from app.services.bus import (
    ControlChannel,
    EventBus,
    InMemoryControlChannel,
    InMemoryEventBus,
    RedisControlChannel,
    RedisEventBus,
)
from app.services.tracing import LangfuseTracer, NoopTracer, Tracer
from app.tools.fetch import FakeFetcher, HttpFetcher, PageFetcher
from app.tools.sandbox import ToolSandbox, UrlPolicy
from app.tools.search import FakeSearch, SearchProvider, SerpAPISearch, TavilySearch

if TYPE_CHECKING:
    from app.services.executor import Executor

log = get_logger(__name__)


def build_search(settings: Settings) -> SearchProvider:
    if settings.search_provider == "tavily":
        if not settings.tavily_api_key:
            raise ValueError("TAVILY_API_KEY is required for SEARCH_PROVIDER=tavily")
        return TavilySearch(settings.tavily_api_key)
    if settings.search_provider == "serpapi":
        if not settings.serpapi_api_key:
            raise ValueError("SERPAPI_API_KEY is required for SEARCH_PROVIDER=serpapi")
        return SerpAPISearch(settings.serpapi_api_key)
    return FakeSearch(latency_ms=settings.fake_tool_latency_ms)


def build_fetcher(settings: Settings) -> PageFetcher:
    if settings.fetch_provider == "http":
        return HttpFetcher()
    return FakeFetcher(latency_ms=settings.fake_tool_latency_ms)


def build_tracer(settings: Settings) -> Tracer:
    if settings.langfuse_enabled:
        assert (
            settings.langfuse_host and settings.langfuse_public_key and settings.langfuse_secret_key
        )
        return LangfuseTracer(
            settings.langfuse_host,
            settings.langfuse_public_key,
            settings.langfuse_secret_key,
            public_url=settings.langfuse_public_url,
        )
    return NoopTracer()


@dataclass
class Container:
    settings: Settings
    bus: EventBus
    control: ControlChannel
    memory: MemoryStore
    checkpointer: BaseCheckpointSaver[Any]
    search: SearchProvider
    fetcher: PageFetcher
    tracer: Tracer
    llm_factory: Callable[[], LLMProvider]
    redis: Redis | None = None
    executor: Executor | None = None
    _closers: list[Any] = field(default_factory=list)

    def sandbox(self) -> ToolSandbox:
        s = self.settings
        return ToolSandbox(
            timeout_seconds=s.tool_timeout_seconds,
            max_retries=s.tool_max_retries,
            backoff_base=s.tool_backoff_base_seconds,
            backoff_max=s.tool_backoff_max_seconds,
        )

    def url_policy(self) -> UrlPolicy:
        return UrlPolicy(
            allowlist=list(self.settings.url_allowlist), denylist=list(self.settings.url_denylist)
        )

    async def aclose(self) -> None:
        for closer in reversed(self._closers):
            try:
                await closer()
            except Exception as exc:  # pragma: no cover - best effort shutdown
                log.warning("container_close_failed", error=str(exc))
        if self.redis is not None:
            await self.redis.aclose()


async def _postgres_checkpointer(settings: Settings) -> tuple[BaseCheckpointSaver[Any], Any]:
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
    from psycopg.rows import dict_row
    from psycopg_pool import AsyncConnectionPool

    pool: AsyncConnectionPool[Any] = AsyncConnectionPool(
        settings.psycopg_conninfo,
        open=False,
        min_size=1,
        max_size=settings.db_pool_size,
        check=AsyncConnectionPool.check_connection,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
    )
    await pool.open()
    saver = AsyncPostgresSaver(pool)
    await saver.setup()
    return saver, pool.close


async def build_container(settings: Settings, **overrides: Any) -> Container:
    closers: list[Any] = []
    redis: Redis | None = None
    if settings.redis_url:
        redis = Redis.from_url(settings.redis_url, decode_responses=True)
        bus: EventBus = RedisEventBus(redis)
        control: ControlChannel = RedisControlChannel(redis)
    else:
        bus, control = InMemoryEventBus(), InMemoryControlChannel()

    memory: MemoryStore
    if settings.is_sqlite:
        memory = InMemoryStore()
        checkpointer: BaseCheckpointSaver[Any] = InMemorySaver()
    else:
        memory = PgVectorStore(get_engine())
        await memory.setup()
        checkpointer, close_pool = await _postgres_checkpointer(settings)
        closers.append(close_pool)

    tracer = build_tracer(settings)
    if isinstance(tracer, LangfuseTracer):
        closers.append(tracer.flush)

    container = Container(
        settings=settings,
        bus=overrides.get("bus", bus),
        control=overrides.get("control", control),
        memory=overrides.get("memory", memory),
        checkpointer=overrides.get("checkpointer", checkpointer),
        search=overrides.get("search") or build_search(settings),
        fetcher=overrides.get("fetcher") or build_fetcher(settings),
        tracer=overrides.get("tracer", tracer),
        llm_factory=overrides.get("llm_factory") or (lambda: build_llm(settings)),
        redis=redis,
        _closers=closers,
    )
    return container


_container: Container | None = None


def set_container(container: Container | None) -> None:
    global _container
    _container = container


def get_container() -> Container:
    if _container is None:
        raise RuntimeError("Container not initialised")
    return _container
