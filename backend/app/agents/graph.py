"""LangGraph state machine wiring the agents together with conditional loops.

    START -> planner -> human_review (interrupt) -> researcher -> critic --(gaps)--> researcher
                ^                                      |  \\                  \\
                +------------- redirect ---------------+   +-> writer <--------+-> END
"""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.errors import GraphInterrupt
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.agents import nodes
from app.agents.context import RunContext
from app.agents.state import ResearchState
from app.services.tracing import now_iso

NodeFn = Callable[[RunContext, ResearchState], Awaitable[dict[str, Any]]]
NODE_NAMES = ("planner", "human_review", "researcher", "critic", "writer")


def _instrument(
    ctx: RunContext, name: str, fn: NodeFn
) -> Callable[[ResearchState], Awaitable[dict[str, Any]]]:
    async def wrapped(state: ResearchState) -> dict[str, Any]:
        if state.get("stop_reason") == "cancelled":
            return {}
        if name in ("researcher", "critic", "writer"):
            await ctx.set_status("running")
        await ctx.emit("node_start", name, f"{name.replace('_', ' ').title()} started")
        start_iso, started = now_iso(), time.perf_counter()
        try:
            result = await fn(ctx, state)
        except GraphInterrupt:
            await ctx.emit("node_waiting", name, "Waiting for human approval of the plan")
            raise
        except Exception as exc:
            await ctx.emit("error", name, f"{name} failed: {exc}")
            ctx.tracer.span(
                ctx.run_id,
                f"node.{name}",
                start=start_iso,
                end=now_iso(),
                level="ERROR",
                output={"error": str(exc)},
            )
            raise
        latency_ms = int((time.perf_counter() - started) * 1000)
        await ctx.recorder.record_step(agent=name, kind="node", name=name, latency_ms=latency_ms)
        ctx.tracer.span(
            ctx.run_id,
            f"node.{name}",
            start=start_iso,
            end=now_iso(),
            output={k: v for k, v in result.items() if k in ("stop_reason", "critique", "title")},
        )
        await ctx.emit(
            "node_end",
            name,
            f"{name.replace('_', ' ').title()} finished in {latency_ms} ms",
            latency_ms=latency_ms,
        )
        return result

    wrapped.__name__ = name
    return wrapped


def route_after_planner(state: ResearchState) -> str:
    if state.get("stop_reason") == "cancelled":
        return END
    return "researcher" if state.get("plan_approved") else "human_review"


def route_after_review(state: ResearchState) -> str:
    return END if state.get("stop_reason") == "cancelled" else "researcher"


def route_after_researcher(state: ResearchState) -> str:
    reason = state.get("stop_reason")
    if reason == "cancelled":
        return END
    if reason in ("stopped", "budget"):
        return "writer"
    if state.get("replan"):
        return "planner"
    return "critic"


def route_after_critic(state: ResearchState) -> str:
    reason = state.get("stop_reason")
    if reason == "cancelled":
        return END
    if reason in ("stopped", "budget"):
        return "writer"
    if state.get("replan"):
        return "planner"
    decision = (state.get("critique") or {}).get("decision")
    return "researcher" if decision == "research_more" else "writer"


def build_graph(
    ctx: RunContext, checkpointer: BaseCheckpointSaver[Any] | None = None
) -> CompiledStateGraph[Any, Any, Any, Any]:
    graph = StateGraph(ResearchState)
    graph.add_node("planner", _instrument(ctx, "planner", nodes.planner))  # type: ignore[call-overload]
    graph.add_node("human_review", _instrument(ctx, "human_review", nodes.human_review))  # type: ignore[call-overload]
    graph.add_node("researcher", _instrument(ctx, "researcher", nodes.researcher))  # type: ignore[call-overload]
    graph.add_node("critic", _instrument(ctx, "critic", nodes.critic))  # type: ignore[call-overload]
    graph.add_node("writer", _instrument(ctx, "writer", nodes.writer))  # type: ignore[call-overload]
    graph.add_edge(START, "planner")
    graph.add_conditional_edges("planner", route_after_planner, ["human_review", "researcher", END])
    graph.add_conditional_edges("human_review", route_after_review, ["researcher", END])
    graph.add_conditional_edges(
        "researcher", route_after_researcher, ["critic", "writer", "planner", END]
    )
    graph.add_conditional_edges(
        "critic", route_after_critic, ["researcher", "writer", "planner", END]
    )
    graph.add_edge("writer", END)
    return graph.compile(checkpointer=checkpointer)


GRAPH_TOPOLOGY: dict[str, Any] = {
    "nodes": [{"id": n} for n in NODE_NAMES],
    "edges": [
        {"source": "planner", "target": "human_review"},
        {"source": "human_review", "target": "researcher"},
        {"source": "researcher", "target": "critic"},
        {"source": "critic", "target": "researcher", "label": "coverage gaps", "loop": True},
        {"source": "critic", "target": "writer"},
        {"source": "researcher", "target": "planner", "label": "redirect", "loop": True},
        {"source": "researcher", "target": "writer", "label": "stop / budget"},
    ],
}
