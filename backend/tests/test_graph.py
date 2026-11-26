"""Graph tests: the full LangGraph pipeline with mocked LLM and mocked search responses."""

from __future__ import annotations

import re
from typing import Any

import pytest
from sqlmodel import col, select

from app.agents.graph import route_after_critic, route_after_researcher
from app.agents.report import validate_citations
from app.core.security import hash_password
from app.db.models import Depth, ResearchRun, RunEvent, RunStatus, RunStep, User
from app.db.session import get_sessionmaker
from app.llm.base import LLMError, LLMRequest, LLMResponse, Usage
from app.llm.fake import FakeLLM
from app.services.container import Container
from app.services.runner import RunService
from app.tools.search import SearchProvider, SearchResult

QUESTION = "What is the current state of solid-state batteries for electric vehicles?"


async def make_run(**kwargs: Any) -> str:
    async with get_sessionmaker()() as session:
        user = User(email=f"u{id(kwargs)}@example.com", hashed_password=hash_password("x" * 8))
        session.add(user)
        await session.commit()
        run = ResearchRun(owner_id=user.id, question=kwargs.pop("question", QUESTION), **kwargs)
        session.add(run)
        await session.commit()
        return run.id


async def get_run(run_id: str) -> ResearchRun:
    async with get_sessionmaker()() as session:
        run = await session.get(ResearchRun, run_id)
        assert run is not None
        return run


async def events(run_id: str, type_: str | None = None) -> list[RunEvent]:
    async with get_sessionmaker()() as session:
        stmt = select(RunEvent).where(RunEvent.run_id == run_id).order_by(col(RunEvent.seq))
        if type_:
            stmt = stmt.where(RunEvent.type == type_)
        return list((await session.exec(stmt)).all())


def assert_valid_citations(report: str, n_sources: int) -> None:
    body = report.split("## Sources")[0]
    cites = [int(n) for n in re.findall(r"\[(\d+)\]", body)]
    assert cites, "report should contain inline citations"
    assert all(1 <= c <= n_sources for c in cites)
    assert set(cites) == set(range(1, n_sources + 1)), "every listed source should be cited"


async def test_full_run_produces_cited_report(container: Container):
    run_id = await make_run(auto_approve=True, depth=Depth.STANDARD)
    await RunService(container).start(run_id)
    run = await get_run(run_id)
    assert run.status == RunStatus.COMPLETED, run.error
    assert run.report_md and run.report_md.startswith("# ")
    assert "## Sources" in run.report_md and "## Executive Summary" in run.report_md
    assert run.sources and all(s["url"].startswith("https://") for s in run.sources)
    assert_valid_citations(run.report_md, len(run.sources))
    assert run.tokens_input > 0 and run.cost_usd > 0 and run.latency_ms > 0

    types = {e.type for e in await events(run_id)}
    assert {
        "node_start",
        "node_end",
        "tool_call",
        "tool_result",
        "llm_call",
        "plan",
        "critique",
        "report",
        "memory",
    } <= types
    started = [e.agent for e in await events(run_id, "node_start")]
    assert started[:2] == ["planner", "human_review"] and started[-1] == "writer"
    fetched = [
        e.data["arguments"]["url"]
        for e in await events(run_id, "tool_call")
        if e.data["tool"] == "fetch_page"
    ]
    assert fetched and not any("adnetwork" in u for u in fetched), (
        "deny-listed host must never be fetched"
    )
    seqs = [e.seq for e in await events(run_id)]
    assert seqs == list(range(1, len(seqs) + 1))

    async with get_sessionmaker()() as session:
        steps = (await session.exec(select(RunStep).where(RunStep.run_id == run_id))).all()
    agents = {s.agent for s in steps if s.kind == "llm"}
    assert agents == {"planner", "researcher", "critic", "writer"}


async def test_human_in_the_loop_interrupt_and_edited_plan(container: Container):
    run_id = await make_run(auto_approve=False, depth=Depth.QUICK)
    service = RunService(container)
    await service.start(run_id)
    run = await get_run(run_id)
    assert run.status == RunStatus.AWAITING_APPROVAL
    assert len(run.plan) == 2
    edited = [
        {"question": "What are the key risks of solid-state batteries for electric vehicles?"},
        {"id": run.plan[0]["id"], "question": run.plan[0]["question"]},
    ]
    await service.resume(run_id, edited)
    run = await get_run(run_id)
    assert run.status == RunStatus.COMPLETED, run.error
    assert [p["question"] for p in run.plan] == [e["question"] for e in edited]
    assert "## What are the key risks of solid-state batteries" in (run.report_md or "")
    approved = await events(run_id, "plan_approved")
    assert approved and approved[0].data["edited"] is True
    # resuming twice is a no-op
    await service.resume(run_id, None)
    assert (await get_run(run_id)).status == RunStatus.COMPLETED


@pytest.mark.parametrize(("depth", "researcher_passes"), [(Depth.QUICK, 1), (Depth.STANDARD, 2)])
async def test_depth_controls_critic_loops(
    container: Container, depth: Depth, researcher_passes: int
):
    run_id = await make_run(auto_approve=True, depth=depth)
    await RunService(container).start(run_id)
    started = [e.agent for e in await events(run_id, "node_start")]
    assert started.count("researcher") == researcher_passes
    critiques = await events(run_id, "critique")
    assert critiques[-1].data["decision"] == "write"


async def test_token_budget_stops_run_gracefully(container: Container):
    run_id = await make_run(auto_approve=True, depth=Depth.DEEP, token_budget=4000)
    await RunService(container).start(run_id)
    run = await get_run(run_id)
    assert run.status == RunStatus.COMPLETED
    assert run.budget_exhausted is True
    assert "token budget" in (run.report_md or "").lower()
    assert run.total_tokens < 4000 + 4000, "run should stop soon after the budget is reached"
    assert [e for e in await events(run_id, "node_start") if e.agent == "writer"]


async def test_stop_command_writes_partial_report(container: Container):
    run_id = await make_run(auto_approve=True)
    await container.control.send(run_id, {"action": "stop"})
    await RunService(container).start(run_id)
    run = await get_run(run_id)
    assert run.status == RunStatus.COMPLETED and run.stopped_early
    assert "stopped early" in (run.report_md or "")


async def test_cancel_command_ends_without_report(container: Container):
    run_id = await make_run(auto_approve=True)
    await container.control.send(run_id, {"action": "cancel"})
    await RunService(container).start(run_id)
    run = await get_run(run_id)
    assert run.status == RunStatus.CANCELLED
    assert run.report_md is None


async def test_redirect_replans_mid_run(container: Container):
    run_id = await make_run(auto_approve=True, depth=Depth.QUICK)
    await container.control.send(
        run_id, {"action": "redirect", "message": "Focus on manufacturing cost"}
    )
    await RunService(container).start(run_id)
    run = await get_run(run_id)
    assert run.status == RunStatus.COMPLETED
    assert run.guidance == ["Focus on manufacturing cost"]
    assert any("manufacturing cost" in p["question"].lower() for p in run.plan)
    assert [e.agent for e in await events(run_id, "node_start")].count("planner") == 2


async def test_forked_plan_is_reused(container: Container):
    plan = [
        {
            "id": "q1",
            "question": "What are the key risks of solid-state batteries?",
            "rationale": "",
            "status": "pending",
            "queries": [],
        }
    ]
    run_id = await make_run(auto_approve=True, depth=Depth.QUICK, plan=plan)
    await RunService(container).start(run_id)
    run = await get_run(run_id)
    assert run.status == RunStatus.COMPLETED
    assert [p["question"] for p in run.plan] == [plan[0]["question"]]
    assert "Reusing" in (await events(run_id, "plan"))[0].message


class ScriptedLLM(FakeLLM):
    """Mocked LLM: misbehaves for selected agents, otherwise defers to the offline fake."""

    def __init__(self, overrides: dict[str, Any]) -> None:
        super().__init__()
        self.overrides = overrides

    async def complete(self, request: LLMRequest) -> LLMResponse:
        override = self.overrides.get(request.agent)
        if override is None:
            return await super().complete(request)
        if isinstance(override, Exception):
            raise override
        text = override(request) if callable(override) else override
        return LLMResponse(text=text, tool_calls=[], usage=Usage(10, 10), model="scripted")


async def test_malformed_llm_outputs_are_handled(container: Container):
    container.llm_factory = lambda: ScriptedLLM(
        {
            "planner": "I refuse to answer in JSON",
            "critic": "not json either",
            "writer": "# Title\n\n## Executive Summary\n\nA claim [1]. A hallucinated citation [99].\n",
        }
    )
    run_id = await make_run(auto_approve=True)
    await RunService(container).start(run_id)
    run = await get_run(run_id)
    assert run.status == RunStatus.COMPLETED, run.error
    assert [p["question"] for p in run.plan] == [QUESTION]  # fallback single sub-question
    assert "[99]" not in (run.report_md or "") and "[1]" in (run.report_md or "")
    assert any("invalid citation" in e.message for e in await events(run_id, "thought"))


async def test_llm_failure_marks_run_failed(container: Container):
    container.llm_factory = lambda: ScriptedLLM({"researcher": LLMError("provider exploded")})
    run_id = await make_run(auto_approve=True)
    await RunService(container).start(run_id)
    run = await get_run(run_id)
    assert run.status == RunStatus.FAILED
    assert "provider exploded" in (run.error or "")
    assert await events(run_id, "error")


class EmptySearch(SearchProvider):
    name = "empty"

    async def search(self, query: str, max_results: int = 5) -> list[SearchResult]:
        return []


async def test_no_search_results_yields_honest_report(container: Container):
    container.search = EmptySearch()
    run_id = await make_run(auto_approve=True, depth=Depth.QUICK)
    await RunService(container).start(run_id)
    run = await get_run(run_id)
    assert run.status == RunStatus.COMPLETED
    assert "No reliable sources" in (run.report_md or "")
    assert run.sources == []


def test_routing_functions():
    assert route_after_researcher({"stop_reason": "cancelled"}) == "__end__"
    assert route_after_researcher({"stop_reason": "budget"}) == "writer"
    assert route_after_researcher({"replan": True}) == "planner"
    assert route_after_researcher({}) == "critic"
    assert route_after_critic({"critique": {"decision": "research_more"}}) == "researcher"
    assert route_after_critic({"critique": {"decision": "write"}}) == "writer"
    assert route_after_critic({"replan": True}) == "planner"


def test_validate_citations():
    text, removed = validate_citations("A [1]. B [7][2].", {1, 2})
    assert text == "A [1]. B [2]." and removed == [7]


class StaticSearch(SearchProvider):
    """Mocked search returning a deny-listed ad page, a flaky host and a normal page."""

    name = "static"

    async def search(self, query: str, max_results: int = 5) -> list[SearchResult]:
        urls = [
            "https://tracker.adnetwork.example/sponsored-battery-deals",
            "https://flaky-news.example/agent-benchmarks-roundup",
            "https://energy-review.example/solid-state-batteries-explained",
        ]
        return [SearchResult(u, "t", "s", 1.0) for u in urls]


async def test_url_policy_and_retries_are_visible_in_events(container: Container):
    container.search = StaticSearch()
    run_id = await make_run(auto_approve=True, depth=Depth.QUICK)
    await RunService(container).start(run_id)
    run = await get_run(run_id)
    assert run.status == RunStatus.COMPLETED
    blocked = await events(run_id, "tool_blocked")
    assert blocked and all("adnetwork" in e.data["url"] for e in blocked)
    retries = await events(run_id, "tool_retry")
    assert retries and retries[0].data["attempt"] == 1
    fetched = [
        e.data["arguments"]["url"]
        for e in await events(run_id, "tool_call")
        if e.data["tool"] == "fetch_page"
    ]
    assert not any("adnetwork" in u for u in fetched)
