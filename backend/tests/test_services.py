from __future__ import annotations

import asyncio
import base64
import json

import httpx
import pytest
from sqlmodel import select

from app.core.config import Settings, get_settings
from app.db.models import ResearchRun, RunStatus, User
from app.db.session import get_sessionmaker
from app.services.bus import InMemoryControlChannel, InMemoryEventBus
from app.services.container import build_fetcher, build_search, build_tracer
from app.services.export import render_pdf, slugify, to_latin1
from app.services.tracing import LangfuseTracer, NoopTracer, now_iso


async def test_langfuse_tracer_batches_ingestion_events():
    captured: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/public/ingestion"
        assert request.headers["authorization"] == "Basic " + base64.b64encode(b"pk:sk").decode()
        captured.append(json.loads(request.content))
        return httpx.Response(207, json={"successes": [], "errors": []})

    tracer = LangfuseTracer(
        "http://langfuse:3000",
        "pk",
        "sk",
        public_url="http://localhost:20420",
        transport=httpx.MockTransport(handler),
    )
    tracer.trace("run1", "research-run", input={"q": "x"}, user_id="u1")
    tracer.span("run1", "node.planner", start=now_iso(), end=now_iso(), output={"ok": True})
    tracer.generation(
        "run1",
        "planner.llm",
        model="m",
        start=now_iso(),
        end=now_iso(),
        input=[],
        output={},
        input_tokens=5,
        output_tokens=7,
        cost_usd=0.01,
    )
    tracer.update_trace("run1", output={"done": True})
    assert tracer.pending == 4
    await tracer.flush()
    await tracer.flush()  # empty flush is a no-op
    assert len(captured) == 1
    types = [e["type"] for e in captured[0]["batch"]]
    assert types == ["trace-create", "span-create", "generation-create", "trace-create"]
    gen = captured[0]["batch"][2]["body"]
    assert gen["traceId"] == "run1" and gen["usage"]["input"] == 5
    assert tracer.trace_url("run1") == "http://localhost:20420/trace/run1"


async def test_langfuse_tracer_tolerates_outages():
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    tracer = LangfuseTracer(
        "http://lf", "pk", "sk", transport=httpx.MockTransport(boom), flush_at=1
    )
    tracer.trace("r", "n")
    await tracer.maybe_flush()  # must not raise
    assert tracer.pending == 0
    noop = NoopTracer()
    noop.trace("r", "n")
    assert noop.trace_url("r") is None and noop.span("r", "s")


async def test_in_memory_bus_and_control_channel():
    bus = InMemoryEventBus()
    async with bus.subscribe("r1") as stream:
        await bus.publish("r1", {"seq": 1})
        await bus.publish("r2", {"seq": 99})
        first = await asyncio.wait_for(stream.__anext__(), 1)
    assert first == {"seq": 1}
    control = InMemoryControlChannel()
    await control.send("r1", {"action": "stop"})
    assert await control.drain("r1") == [{"action": "stop"}]
    assert await control.drain("r1") == []


def test_export_helpers():
    assert to_latin1("a — b “q” …") == 'a - b "q" ...'
    assert slugify("Solid-State Batteries: A Report!") == "solid-state-batteries-a-report"
    assert slugify("!!!") == "report"
    pdf = render_pdf(
        "# Title\n\n## Section\n\nClaim [1] — with unicode.\n\n1. [Src](https://a.example)\n", "T"
    )
    assert pdf.startswith(b"%PDF") and len(pdf) > 500


def test_provider_builders_validate_configuration():
    s = get_settings()
    assert build_search(s).name == "fake" and build_fetcher(s).name == "fake"
    assert build_fetcher(s.model_copy(update={"fetch_provider": "http"})).name == "http"
    with pytest.raises(ValueError, match="TAVILY"):
        build_search(s.model_copy(update={"search_provider": "tavily"}))
    with pytest.raises(ValueError, match="SERPAPI"):
        build_search(s.model_copy(update={"search_provider": "serpapi"}))
    assert (
        build_search(s.model_copy(update={"search_provider": "tavily", "tavily_api_key": "k"})).name
        == "tavily"
    )
    assert isinstance(build_tracer(s), NoopTracer)
    lf = s.model_copy(
        update={
            "langfuse_host": "http://lf",
            "langfuse_public_key": "p",
            "langfuse_secret_key": "k",
        }
    )
    assert isinstance(build_tracer(lf), LangfuseTracer)


def test_settings_parse_csv_lists():
    s = Settings(cors_origins="http://a.com, http://b.com", url_denylist="x.com", _env_file=None)  # type: ignore[call-arg]
    assert s.cors_origins == ["http://a.com", "http://b.com"] and s.url_denylist == ["x.com"]


async def test_seed_creates_users_and_completed_runs():
    from app.seed import DEMO_RUNS, DEMO_USERS, seed

    await seed()
    await seed()  # idempotent
    async with get_sessionmaker()() as session:
        users = (await session.exec(select(User))).all()
        runs = (await session.exec(select(ResearchRun))).all()
    assert len(users) == len(DEMO_USERS)
    assert len(runs) == len(DEMO_RUNS)
    assert all(r.status == RunStatus.COMPLETED and r.report_md for r in runs)
