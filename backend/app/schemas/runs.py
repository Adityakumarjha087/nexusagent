from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_serializer, field_validator

from app.db.models import Depth, RunStatus


class PlanItemIn(BaseModel):
    id: str | None = Field(default=None, max_length=16)
    question: str = Field(min_length=3, max_length=500)
    rationale: str = Field(default="", max_length=500)


class RunCreate(BaseModel):
    question: str = Field(min_length=10, max_length=2000)
    depth: Depth = Depth.STANDARD
    token_budget: int | None = Field(default=None, ge=2000)
    auto_approve: bool = False

    @field_validator("question")
    @classmethod
    def _strip(cls, value: str) -> str:
        value = " ".join(value.split())
        if len(value) < 10:
            raise ValueError("question must be at least 10 characters")
        return value


class ForkIn(BaseModel):
    question: str | None = Field(default=None, min_length=10, max_length=2000)
    depth: Depth | None = None
    token_budget: int | None = Field(default=None, ge=2000)
    auto_approve: bool = False
    plan: list[PlanItemIn] | None = Field(default=None, max_length=12)
    reuse_plan: bool = True


class ApproveIn(BaseModel):
    plan: list[PlanItemIn] | None = Field(default=None, min_length=1, max_length=12)


class RedirectIn(BaseModel):
    message: str = Field(min_length=3, max_length=500)


class RunSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    owner_id: str
    title: str
    question: str
    depth: Depth
    status: RunStatus
    auto_approve: bool
    token_budget: int
    tokens_input: int
    tokens_output: int
    cost_usd: float
    latency_ms: int
    budget_exhausted: bool
    stopped_early: bool
    parent_id: str | None
    parent_kind: str | None
    llm_provider: str
    llm_model: str
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None

    @field_serializer("cost_usd")
    def _round_cost(self, value: float) -> float:
        return round(value, 6)


class RunDetail(RunSummary):
    plan: list[dict[str, Any]]
    sources: list[dict[str, Any]]
    critique: dict[str, Any]
    guidance: list[str]
    report_md: str | None
    error: str | None
    trace_url: str | None


class RunPage(BaseModel):
    items: list[RunSummary]
    total: int
    page: int
    page_size: int


class EventOut(BaseModel):
    seq: int
    type: str
    agent: str | None
    message: str
    data: dict[str, Any]
    created_at: str


class AgentMetrics(BaseModel):
    agent: str
    llm_calls: int
    tool_calls: int
    input_tokens: int
    output_tokens: int
    cost_usd: float
    llm_latency_ms: int
    tool_latency_ms: int
    node_latency_ms: int
    failures: int


class RunMetrics(BaseModel):
    run_id: str
    token_budget: int
    total_tokens: int
    cost_usd: float
    latency_ms: int
    budget_exhausted: bool
    agents: list[AgentMetrics]
