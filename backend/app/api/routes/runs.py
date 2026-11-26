from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header, Query, Request, Response, status
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlmodel import col, select

from app.agents.graph import GRAPH_TOPOLOGY
from app.agents.nodes import normalize_plan
from app.agents.state import DEPTHS
from app.api.deps import ContainerDep, CurrentUser, ExecutorDep, SessionDep, WriterUser, load_run
from app.core.config import get_settings
from app.core.errors import ConflictError, NotFoundError
from app.core.ratelimit import limiter
from app.db.models import ResearchRun, Role, RunEvent, RunStatus, RunStep, utcnow
from app.db.session import get_sessionmaker
from app.schemas.runs import (
    AgentMetrics,
    ApproveIn,
    EventOut,
    ForkIn,
    RedirectIn,
    RunCreate,
    RunDetail,
    RunMetrics,
    RunPage,
    RunSummary,
)
from app.services.export import render_pdf, slugify
from app.services.recorder import RunRecorder, serialize_event

router = APIRouter(prefix="/runs", tags=["runs"])
RUN_LIMIT = get_settings().rate_limit_runs
ACTIVE = (RunStatus.QUEUED, RunStatus.PLANNING, RunStatus.RUNNING)


def _budget(requested: int | None) -> int:
    settings = get_settings()
    return min(requested or settings.default_token_budget, settings.max_token_budget)


async def _create(
    session: Any,
    executor: Any,
    *,
    owner_id: str,
    question: str,
    depth: str,
    token_budget: int,
    auto_approve: bool,
    plan: list[dict[str, Any]] | None = None,
    parent: ResearchRun | None = None,
    parent_kind: str | None = None,
    guidance: list[str] | None = None,
    idempotency_key: str | None = None,
) -> ResearchRun:
    run = ResearchRun(
        owner_id=owner_id,
        question=question,
        title=question[:300],
        depth=depth,  # type: ignore[arg-type]
        token_budget=token_budget,
        auto_approve=auto_approve,
        plan=plan or [],
        parent_id=parent.id if parent else None,
        parent_kind=parent_kind,
        guidance=guidance or [],
        idempotency_key=idempotency_key,
    )
    session.add(run)
    await session.commit()
    await session.refresh(run)
    await executor.start(run.id)
    return run


@router.get("/graph", summary="Agent graph topology (for visualisation)")
async def graph_topology() -> dict[str, Any]:
    return {**GRAPH_TOPOLOGY, "depths": {k: v.to_dict() for k, v in DEPTHS.items()}}


@router.post("", response_model=RunDetail, status_code=status.HTTP_201_CREATED)
@limiter.limit(RUN_LIMIT)
async def create_run(
    request: Request,
    response: Response,
    body: RunCreate,
    user: WriterUser,
    session: SessionDep,
    executor: ExecutorDep,
    idempotency_key: str | None = Header(
        default=None,
        alias="Idempotency-Key",
        min_length=8,
        max_length=100,
        pattern=r"^[A-Za-z0-9_\-:.]+$",
    ),
) -> ResearchRun:
    """Start a research run. Send an `Idempotency-Key` header to make retries safe."""
    if idempotency_key:
        existing = (
            await session.exec(
                select(ResearchRun).where(
                    ResearchRun.owner_id == user.id, ResearchRun.idempotency_key == idempotency_key
                )
            )
        ).first()
        if existing is not None:
            response.status_code = status.HTTP_200_OK
            return existing
    try:
        return await _create(
            session,
            executor,
            owner_id=user.id,
            question=body.question,
            depth=body.depth.value,
            token_budget=_budget(body.token_budget),
            auto_approve=body.auto_approve,
            idempotency_key=idempotency_key,
        )
    except IntegrityError:
        # Concurrent duplicate with the same key: return the winner.
        await session.rollback()
        winner = (
            await session.exec(
                select(ResearchRun).where(
                    ResearchRun.owner_id == user.id, ResearchRun.idempotency_key == idempotency_key
                )
            )
        ).first()
        if winner is None:
            raise
        response.status_code = status.HTTP_200_OK
        return winner


@router.get("", response_model=RunPage)
async def list_runs(
    user: CurrentUser,
    session: SessionDep,
    status_: RunStatus | None = Query(default=None, alias="status"),
    q: str | None = Query(default=None, max_length=200),
    mine: bool = False,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> RunPage:
    stmt = select(ResearchRun)
    if user.role == Role.RESEARCHER or mine:
        stmt = stmt.where(ResearchRun.owner_id == user.id)
    if status_ is not None:
        stmt = stmt.where(ResearchRun.status == status_)
    if q:
        like = f"%{q.lower()}%"
        stmt = stmt.where(
            or_(
                func.lower(ResearchRun.question).like(like),
                func.lower(ResearchRun.title).like(like),
            )
        )
    total = (await session.exec(select(func.count()).select_from(stmt.subquery()))).one()
    rows = await session.exec(
        stmt.order_by(col(ResearchRun.created_at).desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return RunPage(
        items=[RunSummary.model_validate(r) for r in rows.all()],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/{run_id}", response_model=RunDetail)
async def get_run(run_id: str, user: CurrentUser, session: SessionDep) -> ResearchRun:
    return await load_run(session, run_id, user)


@router.delete("/{run_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_run(run_id: str, user: WriterUser, session: SessionDep) -> None:
    run = await load_run(session, run_id, user, write=True)
    if run.status in ACTIVE:
        raise ConflictError("Cancel the run before deleting it")
    for model in (RunEvent, RunStep):
        rows = await session.exec(select(model).where(model.run_id == run_id))
        for row in rows.all():
            await session.delete(row)
    await session.delete(run)
    await session.commit()


@router.get("/{run_id}/events", response_model=list[EventOut])
async def list_events(
    run_id: str,
    user: CurrentUser,
    session: SessionDep,
    after: int = Query(default=0, ge=0),
    limit: int = Query(default=1000, ge=1, le=5000),
) -> list[dict[str, Any]]:
    await load_run(session, run_id, user)
    rows = await session.exec(
        select(RunEvent)
        .where(RunEvent.run_id == run_id, RunEvent.seq > after)
        .order_by(col(RunEvent.seq))
        .limit(limit)
    )
    return [serialize_event(e) for e in rows.all()]


@router.post("/{run_id}/approve", response_model=RunDetail)
async def approve_plan(
    run_id: str, body: ApproveIn, user: WriterUser, session: SessionDep, executor: ExecutorDep
) -> ResearchRun:
    run = await load_run(session, run_id, user, write=True)
    if run.status != RunStatus.AWAITING_APPROVAL:
        raise ConflictError(f"Run is {run.status.value}, not awaiting approval")
    plan = None
    if body.plan is not None:
        plan = normalize_plan([p.model_dump() for p in body.plan], run.plan)  # type: ignore[arg-type]
        run.plan = plan  # type: ignore[assignment]
    session.add(run)
    await session.commit()
    await executor.resume(run.id, plan)  # type: ignore[arg-type]
    await session.refresh(run)
    return run


async def _control(session: Any, container: Any, run: ResearchRun, command: dict[str, Any]) -> None:
    await container.control.send(run.id, command)
    recorder = RunRecorder(run.id, container.bus, get_sessionmaker())
    await recorder.emit(
        "control_request",
        agent="human",
        message=f"User requested {command['action']}",
        data=command,
    )


@router.post("/{run_id}/redirect", status_code=status.HTTP_202_ACCEPTED)
async def redirect_run(
    run_id: str, body: RedirectIn, user: WriterUser, session: SessionDep, container: ContainerDep
) -> dict[str, str]:
    run = await load_run(session, run_id, user, write=True)
    if run.status == RunStatus.AWAITING_APPROVAL:
        run.guidance = [*run.guidance, body.message]
        session.add(run)
        await session.commit()
        return {"status": "queued", "detail": "Guidance will be applied once the plan is approved"}
    if run.status.is_terminal:
        raise ConflictError(f"Run already {run.status.value}")
    await _control(session, container, run, {"action": "redirect", "message": body.message})
    return {"status": "accepted"}


@router.post("/{run_id}/stop", status_code=status.HTTP_202_ACCEPTED)
async def stop_run(
    run_id: str, user: WriterUser, session: SessionDep, container: ContainerDep
) -> dict[str, str]:
    """Gracefully stop research and write the report from what has been gathered."""
    run = await load_run(session, run_id, user, write=True)
    if run.status.is_terminal or run.status == RunStatus.AWAITING_APPROVAL:
        raise ConflictError(f"Run is {run.status.value}; nothing to stop")
    await _control(session, container, run, {"action": "stop"})
    return {"status": "accepted"}


@router.post("/{run_id}/cancel", status_code=status.HTTP_202_ACCEPTED)
async def cancel_run(
    run_id: str, user: WriterUser, session: SessionDep, container: ContainerDep
) -> dict[str, str]:
    run = await load_run(session, run_id, user, write=True)
    if run.status.is_terminal:
        raise ConflictError(f"Run already {run.status.value}")
    if run.status in (RunStatus.AWAITING_APPROVAL, RunStatus.QUEUED):
        run.status = RunStatus.CANCELLED
        run.completed_at = utcnow()
        session.add(run)
        await session.commit()
        recorder = RunRecorder(run.id, container.bus, get_sessionmaker())
        await recorder.emit("run_status", message="Run cancelled", data={"status": "cancelled"})
        return {"status": "cancelled"}
    await _control(session, container, run, {"action": "cancel"})
    return {"status": "accepted"}


@router.post("/{run_id}/rerun", response_model=RunDetail, status_code=status.HTTP_201_CREATED)
@limiter.limit(RUN_LIMIT)
async def rerun(
    request: Request,
    run_id: str,
    user: WriterUser,
    session: SessionDep,
    executor: ExecutorDep,
    auto_approve: bool = False,
) -> ResearchRun:
    source = await load_run(session, run_id, user)
    return await _create(
        session,
        executor,
        owner_id=user.id,
        question=source.question,
        depth=source.depth.value,
        token_budget=source.token_budget,
        auto_approve=auto_approve or source.auto_approve,
        parent=source,
        parent_kind="rerun",
    )


@router.post("/{run_id}/fork", response_model=RunDetail, status_code=status.HTTP_201_CREATED)
@limiter.limit(RUN_LIMIT)
async def fork(
    request: Request,
    run_id: str,
    body: ForkIn,
    user: WriterUser,
    session: SessionDep,
    executor: ExecutorDep,
) -> ResearchRun:
    source = await load_run(session, run_id, user)
    plan: list[dict[str, Any]] | None = None
    if body.plan:
        plan = [dict(p) for p in normalize_plan([p.model_dump() for p in body.plan])]
    elif body.reuse_plan and source.plan and body.question is None:
        plan = [{**p, "status": "pending", "queries": []} for p in source.plan]
    return await _create(
        session,
        executor,
        owner_id=user.id,
        question=body.question or source.question,
        depth=(body.depth or source.depth).value,
        token_budget=_budget(body.token_budget or source.token_budget),
        auto_approve=body.auto_approve,
        plan=plan,
        parent=source,
        parent_kind="fork",
    )


@router.get("/{run_id}/metrics", response_model=RunMetrics)
async def run_metrics(run_id: str, user: CurrentUser, session: SessionDep) -> RunMetrics:
    run = await load_run(session, run_id, user)
    steps = (await session.exec(select(RunStep).where(RunStep.run_id == run_id))).all()
    agents: dict[str, AgentMetrics] = {}
    for step in steps:
        agent_name = step.agent
        m = agents.setdefault(
            agent_name,
            AgentMetrics(
                agent=agent_name,
                llm_calls=0,
                tool_calls=0,
                input_tokens=0,
                output_tokens=0,
                cost_usd=0.0,
                llm_latency_ms=0,
                tool_latency_ms=0,
                node_latency_ms=0,
                failures=0,
            ),
        )
        if step.kind == "llm":
            m.llm_calls += 1
            m.input_tokens += step.input_tokens
            m.output_tokens += step.output_tokens
            m.cost_usd = round(m.cost_usd + step.cost_usd, 6)
            m.llm_latency_ms += step.latency_ms
        elif step.kind == "tool":
            m.tool_calls += 1
            m.tool_latency_ms += step.latency_ms
        else:
            m.node_latency_ms += step.latency_ms
        if not step.ok:
            m.failures += 1
    order = ["planner", "human_review", "researcher", "critic", "writer"]
    ordered = sorted(
        agents.values(), key=lambda a: order.index(a.agent) if a.agent in order else 99
    )
    return RunMetrics(
        run_id=run.id,
        token_budget=run.token_budget,
        total_tokens=run.total_tokens,
        cost_usd=round(run.cost_usd, 6),
        latency_ms=run.latency_ms,
        budget_exhausted=run.budget_exhausted,
        agents=ordered,
    )


@router.get(
    "/{run_id}/export", responses={200: {"content": {"text/markdown": {}, "application/pdf": {}}}}
)
async def export_report(
    run_id: str,
    user: CurrentUser,
    session: SessionDep,
    format: str = Query(default="md", pattern="^(md|pdf)$"),
) -> Response:
    run = await load_run(session, run_id, user)
    if not run.report_md:
        raise NotFoundError("Report not available yet")
    name = slugify(run.title or run.question)
    if format == "pdf":
        return Response(
            content=render_pdf(run.report_md, run.title),
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{name}.pdf"'},
        )
    return Response(
        content=run.report_md,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}.md"'},
    )
