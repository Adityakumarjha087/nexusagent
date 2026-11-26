"""Executes research runs: builds the per-run context + graph and drives it to an interrupt/end."""

from __future__ import annotations

import time
from typing import Any

from langgraph.types import Command

from app.agents.context import BudgetTracker, RunContext
from app.agents.graph import build_graph
from app.agents.state import DEPTHS, ResearchState
from app.core.logging import get_logger
from app.db.models import ResearchRun, RunStatus, utcnow
from app.db.session import get_sessionmaker
from app.services.container import Container
from app.services.recorder import RunRecorder

log = get_logger(__name__)


class RunService:
    def __init__(self, container: Container) -> None:
        self.c = container

    async def _load(self, run_id: str) -> ResearchRun | None:
        async with get_sessionmaker()() as session:
            return await session.get(ResearchRun, run_id)

    def _context(self, run: ResearchRun) -> RunContext:
        settings = self.c.settings
        llm = self.c.llm_factory()
        return RunContext(
            run_id=run.id,
            owner_id=run.owner_id,
            llm=llm,
            search=self.c.search,
            fetcher=self.c.fetcher,
            sandbox=self.c.sandbox(),
            policy=self.c.url_policy(),
            memory=self.c.memory,
            recorder=RunRecorder(run.id, self.c.bus, get_sessionmaker()),
            control=self.c.control,
            tracer=self.c.tracer,
            budget=BudgetTracker(run.token_budget, run.tokens_input, run.tokens_output),
            depth=DEPTHS[run.depth.value],
            max_output_tokens=settings.llm_max_output_tokens,
            max_page_chars=settings.max_page_chars,
            status=run.status.value,
        )

    @staticmethod
    def _config(run_id: str) -> dict[str, Any]:
        return {"configurable": {"thread_id": run_id}, "recursion_limit": 80}

    async def start(self, run_id: str) -> None:
        run = await self._load(run_id)
        if run is None or run.status != RunStatus.QUEUED:
            log.warning("run_start_skipped", run_id=run_id, status=getattr(run, "status", None))
            return
        ctx = self._context(run)
        await ctx.recorder.persist(
            started_at=utcnow(),
            llm_provider=ctx.llm.name,
            llm_model=ctx.llm.model,
            trace_url=self.c.tracer.trace_url(run.id),
        )
        await ctx.set_status(RunStatus.PLANNING.value)
        self.c.tracer.trace(
            run.id,
            "research-run",
            input={"question": run.question},
            metadata={
                "depth": run.depth.value,
                "budget": run.token_budget,
                "provider": ctx.llm.name,
                "model": ctx.llm.model,
            },
            user_id=run.owner_id,
        )
        initial: ResearchState = {
            "run_id": run.id,
            "question": run.question,
            "depth": run.depth.value,
            "auto_approve": run.auto_approve,
            "plan": run.plan,  # type: ignore[typeddict-item]
            "plan_seeded": bool(run.plan),
            "plan_approved": False,
            "guidance": list(run.guidance),
            "replan": False,
            "sources": [],
            "findings": [],
            "critic_loops": 0,
            "stop_reason": None,
        }
        await self._drive(ctx, initial)

    async def resume(self, run_id: str, plan: list[dict[str, Any]] | None) -> None:
        run = await self._load(run_id)
        if run is None or run.status != RunStatus.AWAITING_APPROVAL:
            log.warning("run_resume_skipped", run_id=run_id)
            return
        ctx = self._context(run)
        await ctx.set_status(RunStatus.RUNNING.value)
        await self._drive(ctx, Command(resume={"plan": plan}))

    async def _drive(self, ctx: RunContext, graph_input: Any) -> None:
        graph = build_graph(ctx, self.c.checkpointer)
        config = self._config(ctx.run_id)
        started = time.perf_counter()
        try:
            await graph.ainvoke(graph_input, config)  # type: ignore[call-overload]
            snapshot = await graph.aget_state(config)  # type: ignore[arg-type]
            elapsed = int((time.perf_counter() - started) * 1000)
            await self._add_latency(ctx, elapsed)
            if snapshot.next:
                await ctx.set_status(
                    RunStatus.AWAITING_APPROVAL.value,
                    "Plan ready for review",
                    plan=snapshot.values.get("plan", []),
                )
            else:
                await self._finalize(ctx, snapshot.values)
        except Exception as exc:
            log.exception("run_failed", run_id=ctx.run_id)
            await self._add_latency(ctx, int((time.perf_counter() - started) * 1000))
            await ctx.recorder.persist(error=str(exc)[:2000], completed_at=utcnow())
            await ctx.set_status(RunStatus.FAILED.value, f"Run failed: {exc}")
        finally:
            await ctx.llm.aclose()
            await self.c.tracer.flush()

    async def _add_latency(self, ctx: RunContext, elapsed_ms: int) -> None:
        run = await self._load(ctx.run_id)
        if run is not None:
            await ctx.recorder.persist(latency_ms=run.latency_ms + elapsed_ms)

    async def _finalize(self, ctx: RunContext, values: dict[str, Any]) -> None:
        reason = values.get("stop_reason")
        if reason == "cancelled":
            await ctx.recorder.persist(completed_at=utcnow(), stopped_early=True)
            await ctx.set_status(RunStatus.CANCELLED.value, "Run cancelled")
            self.c.tracer.update_trace(ctx.run_id, metadata={"status": "cancelled"})
            return
        await ctx.recorder.persist(
            report_md=values.get("report"),
            title=values.get("title") or values.get("question", "")[:300],
            sources=values.get("cited_sources", []),
            plan=values.get("plan", []),
            critique=values.get("critique") or {},
            budget_exhausted=reason == "budget",
            stopped_early=reason == "stopped",
            completed_at=utcnow(),
        )
        self.c.tracer.update_trace(
            ctx.run_id,
            output={"title": values.get("title"), "report_chars": len(values.get("report") or "")},
            metadata={"status": "completed", "tokens": ctx.budget.used, "stop_reason": reason},
        )
        await ctx.set_status(
            RunStatus.COMPLETED.value, "Report ready", budget_exhausted=reason == "budget"
        )
