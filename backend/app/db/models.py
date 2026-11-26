"""SQLModel ORM models."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import JSON, Column, DateTime, Index, Text
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(UTC)


def new_id() -> str:
    return uuid.uuid4().hex


def _ts(**kwargs: Any) -> Any:
    return Field(default_factory=utcnow, sa_type=DateTime(timezone=True), **kwargs)


class Role(StrEnum):
    ADMIN = "admin"
    RESEARCHER = "researcher"
    VIEWER = "viewer"


class RunStatus(StrEnum):
    QUEUED = "queued"
    PLANNING = "planning"
    AWAITING_APPROVAL = "awaiting_approval"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"

    @property
    def is_terminal(self) -> bool:
        return self in {RunStatus.COMPLETED, RunStatus.FAILED, RunStatus.CANCELLED}


class Depth(StrEnum):
    QUICK = "quick"
    STANDARD = "standard"
    DEEP = "deep"


class User(SQLModel, table=True):
    __tablename__ = "users"

    id: str = Field(default_factory=new_id, primary_key=True, max_length=32)
    email: str = Field(index=True, unique=True, max_length=320)
    full_name: str = Field(default="", max_length=200)
    hashed_password: str
    role: Role = Field(default=Role.RESEARCHER)
    is_active: bool = True
    created_at: datetime = _ts()


class RefreshToken(SQLModel, table=True):
    __tablename__ = "refresh_tokens"

    id: str = Field(primary_key=True, max_length=32)  # jti
    user_id: str = Field(foreign_key="users.id", index=True, max_length=32)
    token_hash: str = Field(max_length=64)
    expires_at: datetime = Field(sa_type=DateTime(timezone=True))
    revoked_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))
    created_at: datetime = _ts()


class ResearchRun(SQLModel, table=True):
    __tablename__ = "research_runs"
    __table_args__ = (
        Index("ix_runs_owner_created", "owner_id", "created_at"),
        Index("ux_runs_owner_idempotency", "owner_id", "idempotency_key", unique=True),
    )

    id: str = Field(default_factory=new_id, primary_key=True, max_length=32)
    owner_id: str = Field(foreign_key="users.id", index=True, max_length=32)
    title: str = Field(default="", max_length=300)
    question: str = Field(sa_column=Column(Text, nullable=False))
    depth: Depth = Field(default=Depth.STANDARD)
    status: RunStatus = Field(default=RunStatus.QUEUED, index=True)
    auto_approve: bool = False
    token_budget: int = 60000
    parent_id: str | None = Field(default=None, index=True, max_length=32)
    parent_kind: str | None = Field(default=None, max_length=16)  # rerun | fork
    idempotency_key: str | None = Field(default=None, max_length=100)

    plan: list[dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON))
    sources: list[dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON))
    critique: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    report_md: str | None = Field(default=None, sa_column=Column(Text))
    guidance: list[str] = Field(default_factory=list, sa_column=Column(JSON))

    tokens_input: int = 0
    tokens_output: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0
    budget_exhausted: bool = False
    stopped_early: bool = False
    error: str | None = Field(default=None, sa_column=Column(Text))
    llm_provider: str = Field(default="fake", max_length=32)
    llm_model: str = Field(default="", max_length=100)
    trace_url: str | None = Field(default=None, max_length=500)

    created_at: datetime = _ts(index=True)
    started_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))
    completed_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))

    @property
    def total_tokens(self) -> int:
        return self.tokens_input + self.tokens_output


class RunEvent(SQLModel, table=True):
    __tablename__ = "run_events"
    __table_args__ = (Index("ix_events_run_seq", "run_id", "seq", unique=True),)

    id: int | None = Field(default=None, primary_key=True)
    run_id: str = Field(foreign_key="research_runs.id", max_length=32)
    seq: int
    type: str = Field(max_length=40)
    agent: str | None = Field(default=None, max_length=40)
    message: str = Field(default="", sa_column=Column(Text))
    data: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = _ts()


class RunStep(SQLModel, table=True):
    """One metered unit of work (LLM call, tool call or node execution)."""

    __tablename__ = "run_steps"

    id: int | None = Field(default=None, primary_key=True)
    run_id: str = Field(foreign_key="research_runs.id", index=True, max_length=32)
    agent: str = Field(max_length=40)
    kind: str = Field(max_length=16)  # llm | tool | node
    name: str = Field(max_length=100)
    model: str | None = Field(default=None, max_length=100)
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0
    ok: bool = True
    created_at: datetime = _ts()
