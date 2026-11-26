"""LangGraph state schema and depth presets."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Literal, TypedDict

StopReason = Literal["stopped", "budget", "cancelled"]


class SubQuestion(TypedDict):
    id: str
    question: str
    rationale: str
    status: str  # pending | done
    queries: list[str]


class Source(TypedDict):
    id: int
    url: str
    title: str
    snippet: str
    published: str | None


class Finding(TypedDict):
    id: str
    sub_question_id: str
    claim: str
    source_id: int
    support_score: float
    supported: bool


class ResearchState(TypedDict, total=False):
    run_id: str
    question: str
    depth: str
    auto_approve: bool
    plan: list[SubQuestion]
    plan_approved: bool
    plan_seeded: bool
    guidance: list[str]
    replan: bool
    sources: list[Source]
    findings: list[Finding]
    critique: dict[str, Any]
    critic_loops: int
    report: str
    cited_sources: list[dict[str, Any]]
    title: str
    stop_reason: StopReason | None


@dataclass(frozen=True, slots=True)
class DepthConfig:
    max_subquestions: int
    sources_per_question: int
    max_critic_loops: int
    min_sources_per_question: int
    max_tool_turns: int = 4

    def to_dict(self) -> dict[str, int]:
        return asdict(self)


DEPTHS: dict[str, DepthConfig] = {
    "quick": DepthConfig(max_subquestions=2, sources_per_question=2, max_critic_loops=0,
                         min_sources_per_question=1),
    "standard": DepthConfig(max_subquestions=4, sources_per_question=3, max_critic_loops=1,
                            min_sources_per_question=2),
    "deep": DepthConfig(max_subquestions=6, sources_per_question=5, max_critic_loops=2,
                        min_sources_per_question=3),
}
