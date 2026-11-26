"""Agent node implementations: Planner, Human review, Researcher, Critic, Writer."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from langgraph.types import interrupt

from app.agents import prompts
from app.agents.context import BudgetExceeded, RunContext, SourceRegistry
from app.agents.guardrails import looks_like_injection, strip_markup
from app.agents.report import (
    compose_report,
    extract_title,
    sources_section,
    validate_citations,
)
from app.agents.state import Finding, ResearchState, SubQuestion
from app.core.text import support_score, truncate
from app.llm.base import LLMError, Message, ToolSpec, parse_json_payload

TOOLS = [ToolSpec(t["name"], t["description"], t["parameters"]) for t in prompts.TOOLS_SCHEMA]
UNSUPPORTED_THRESHOLD = 0.35
WRITER_RESERVE_TOKENS = 1500


def normalize_plan(
    items: list[dict[str, Any]], previous: list[SubQuestion] | None = None
) -> list[SubQuestion]:
    """Coerce user/LLM-supplied plan items into SubQuestions with stable ids."""
    previous = previous or []
    by_question = {p["question"]: p for p in previous}
    used_ids: set[str] = set()
    plan: list[SubQuestion] = []
    next_n = 1 + max((int(p["id"][1:]) for p in previous if p["id"][1:].isdigit()), default=0)
    for item in items:
        question = str(item.get("question", "")).strip()
        if not question:
            continue
        prior = by_question.get(question)
        sid = str(item.get("id") or (prior["id"] if prior else ""))
        if not sid or sid in used_ids:
            sid = f"q{next_n}"
            next_n += 1
        while sid in used_ids:
            sid = f"q{next_n}"
            next_n += 1
        used_ids.add(sid)
        plan.append(
            {
                "id": sid,
                "question": truncate(question, 500),
                "rationale": str(item.get("rationale") or (prior["rationale"] if prior else "")),
                "status": str(item.get("status") or (prior["status"] if prior else "pending")),
                "queries": list(item.get("queries") or []),
            }
        )
    return plan


# --------------------------------------------------------------------------- planner
async def planner(ctx: RunContext, state: ResearchState) -> dict[str, Any]:
    if state.get("plan_seeded") and state.get("plan") and not state.get("replan"):
        plan = normalize_plan(list(state["plan"]))  # type: ignore[arg-type]
        await ctx.emit(
            "plan",
            "planner",
            f"Reusing {len(plan)} sub-questions from the forked session",
            plan=plan,
        )
        return {"plan": plan, "plan_seeded": False}
    replan = bool(state.get("replan"))
    existing = state.get("plan", []) if replan else []
    guidance = state.get("guidance", [])
    payload = {
        "question": state["question"],
        "max_subquestions": ctx.depth.max_subquestions,
        "guidance": guidance if replan or not existing else [],
        "existing_plan": [
            {"question": p["question"], "rationale": p["rationale"]} for p in existing
        ],
    }
    if not replan and guidance:
        payload["guidance"] = guidance
    thought = ""
    try:
        resp = await ctx.call_llm(
            "planner",
            prompts.PLANNER,
            [Message("user", prompts.wrap_input(payload))],
            json_mode=True,
        )
        data = parse_json_payload(resp.text)
        thought = str(data.get("thought", ""))
        items = list(data.get("sub_questions", []))
    except (LLMError, AttributeError, TypeError):
        items = [
            {"question": state["question"], "rationale": "Fallback: plan could not be parsed."}
        ]
    limit = ctx.depth.max_subquestions + len(guidance)
    plan = normalize_plan(items[:limit], existing)
    if thought:
        await ctx.emit("thought", "planner", thought)
    await ctx.emit("plan", "planner", f"Proposed {len(plan)} sub-questions", plan=plan)
    await ctx.recorder.persist(plan=plan, guidance=guidance)
    updates: dict[str, Any] = {"plan": plan}
    if replan:
        updates.update(replan=False, plan_approved=True)
    return updates


# ---------------------------------------------------------------------- human review
async def human_review(ctx: RunContext, state: ResearchState) -> dict[str, Any]:
    if state.get("auto_approve") or state.get("plan_approved"):
        return {"plan_approved": True}
    decision = interrupt({"type": "plan_approval", "plan": state["plan"]})
    edited = decision.get("plan") if isinstance(decision, dict) else None
    plan = normalize_plan(edited, state["plan"]) if edited else state["plan"]
    if not plan:
        plan = state["plan"]
    changed = [p["question"] for p in plan] != [p["question"] for p in state["plan"]]
    await ctx.emit(
        "plan_approved",
        "human",
        "Plan approved" + (" with edits" if changed else ""),
        plan=plan,
        edited=changed,
    )
    await ctx.recorder.persist(plan=plan)
    return {"plan": plan, "plan_approved": True}


# ------------------------------------------------------------------------ researcher
async def _research_subquestion(
    ctx: RunContext, state: ResearchState, sub_q: SubQuestion, registry: SourceRegistry
) -> list[dict[str, Any]]:
    payload = {
        "main_question": state["question"],
        "sub_question": sub_q["question"],
        "sources_per_question": ctx.depth.sources_per_question,
        "queries": sub_q.get("queries") or [sub_q["question"]],
        "known_urls": [s["url"] for s in registry.sources] if sub_q.get("queries") else [],
    }
    messages = [Message("user", prompts.wrap_input(payload))]
    for _turn in range(ctx.depth.max_tool_turns):
        resp = await ctx.call_llm("researcher", prompts.RESEARCHER, messages, tools=TOOLS)
        if not resp.tool_calls:
            return _parse_findings(resp.text)
        if resp.text:
            await ctx.emit("thought", "researcher", resp.text, sub_question_id=sub_q["id"])
        messages.append(
            Message(
                "assistant", resp.text, tool_calls=resp.tool_calls, provider_raw=resp.provider_raw
            )
        )
        results = await asyncio.gather(
            *(
                ctx.call_tool("researcher", tc.name, tc.arguments, registry)
                for tc in resp.tool_calls
            )
        )
        for tc, result in zip(resp.tool_calls, results, strict=True):
            messages.append(
                Message("tool", json.dumps(result), tool_call_id=tc.id, tool_name=tc.name)
            )
    messages.append(
        Message(
            "user",
            "Tool budget for this sub-question is used up. Respond now with the findings JSON.",
        )
    )
    resp = await ctx.call_llm("researcher", prompts.RESEARCHER, messages)
    return _parse_findings(resp.text)


def _parse_findings(text: str) -> list[dict[str, Any]]:
    try:
        data = parse_json_payload(text)
    except LLMError:
        return []
    raw = data.get("findings", []) if isinstance(data, dict) else []
    return [f for f in raw if isinstance(f, dict) and f.get("claim") and f.get("source_id")]


async def researcher(ctx: RunContext, state: ResearchState) -> dict[str, Any]:
    updates = await ctx.poll_control(state)
    if updates.get("stop_reason") or updates.get("replan"):
        return updates
    registry = SourceRegistry(list(state.get("sources", [])))
    findings: list[Finding] = list(state.get("findings", []))
    seen = {(f["sub_question_id"], f["claim"], f["source_id"]) for f in findings}
    plan: list[SubQuestion] = [dict(q) for q in state["plan"]]  # type: ignore[misc]
    for sub_q in plan:
        if sub_q["status"] == "done":
            continue
        control = await ctx.poll_control({**state, **updates})  # type: ignore[typeddict-item]
        updates.update(control)
        if updates.get("stop_reason") or updates.get("replan"):
            break
        await ctx.emit(
            "subquestion_start", "researcher", sub_q["question"], sub_question_id=sub_q["id"]
        )
        try:
            raw = await _research_subquestion(ctx, state, sub_q, registry)
        except BudgetExceeded:
            updates["stop_reason"] = "budget"
            await ctx.emit("budget", "researcher", "Token budget exhausted; stopping research")
            break
        valid_ids = {s["id"] for s in registry.sources}
        new: list[Finding] = []
        for item in raw:
            try:
                source_id = int(item["source_id"])
            except (TypeError, ValueError):
                continue
            claim = truncate(strip_markup(str(item["claim"])), 600)
            if looks_like_injection(claim):
                await ctx.emit(
                    "guardrail",
                    "researcher",
                    f"Dropped a suspected prompt-injection passage from source [{source_id}]",
                    source_id=source_id,
                )
                continue
            if source_id not in valid_ids or (sub_q["id"], claim, source_id) in seen:
                continue
            evidence = await ctx.memory.source_text(ctx.run_id, source_id)
            score = round(support_score(claim, evidence), 3)
            seen.add((sub_q["id"], claim, source_id))
            new.append(
                {
                    "id": f"f{len(findings) + len(new) + 1}",
                    "sub_question_id": sub_q["id"],
                    "claim": claim,
                    "source_id": source_id,
                    "support_score": score,
                    "supported": score >= UNSUPPORTED_THRESHOLD,
                }
            )
        findings.extend(new)
        sub_q["status"] = "done"
        sub_q["queries"] = []
        await ctx.emit(
            "findings",
            "researcher",
            f"{len(new)} findings for {sub_q['id']}",
            sub_question_id=sub_q["id"],
            findings=new,
        )
    await ctx.recorder.persist(plan=plan, sources=registry.sources)
    return {**updates, "plan": plan, "sources": registry.sources, "findings": findings}


# ---------------------------------------------------------------------------- critic
async def critic(ctx: RunContext, state: ResearchState) -> dict[str, Any]:
    updates = await ctx.poll_control(state)
    if updates.get("stop_reason") or updates.get("replan"):
        return updates
    plan = state["plan"]
    findings: list[Finding] = [Finding(**f) for f in state.get("findings", [])]
    loops = state.get("critic_loops", 0)
    payload = {
        "question": state["question"],
        "plan": [{"id": p["id"], "question": p["question"]} for p in plan],
        "findings": [
            {k: f[k] for k in ("id", "sub_question_id", "claim", "source_id", "support_score")}
            for f in findings
        ],
        "loop": loops,
        "max_loops": ctx.depth.max_critic_loops,
        "min_sources_per_question": ctx.depth.min_sources_per_question,
    }
    thought = ""
    data: Any
    try:
        resp = await ctx.call_llm(
            "critic", prompts.CRITIC, [Message("user", prompts.wrap_input(payload))], json_mode=True
        )
        data = parse_json_payload(resp.text)
        thought = str(data.get("thought", ""))
    except BudgetExceeded:
        return {
            **updates,
            "stop_reason": "budget",
            "critique": {"decision": "write", "verdict": "budget"},
        }
    except LLMError:
        data = {"verdict": "sufficient", "gaps": [], "unsupported_claim_ids": []}
    plan_ids = {p["id"] for p in plan}
    unsupported = {str(i) for i in data.get("unsupported_claim_ids", [])}
    unsupported |= {f["id"] for f in findings if f["support_score"] < UNSUPPORTED_THRESHOLD}
    for f in findings:
        f["supported"] = f["id"] not in unsupported
    gaps = [
        g
        for g in data.get("gaps", [])
        if isinstance(g, dict) and g.get("sub_question_id") in plan_ids
    ]
    research_more = (
        data.get("verdict") == "needs_more" and bool(gaps) and loops < ctx.depth.max_critic_loops
    )
    new_plan: list[SubQuestion] = [dict(p) for p in plan]  # type: ignore[misc]
    if research_more:
        for gap in gaps:
            for p in new_plan:
                if p["id"] == gap["sub_question_id"]:
                    p["status"] = "pending"
                    p["queries"] = [str(gap.get("follow_up_query") or p["question"])]
    critique = {
        "verdict": data.get("verdict", "sufficient"),
        "thought": thought,
        "gaps": gaps,
        "unsupported_claim_ids": sorted(unsupported),
        "loop": loops + 1,
        "decision": "research_more" if research_more else "write",
    }
    if thought:
        await ctx.emit("thought", "critic", thought)
    await ctx.emit(
        "critique",
        "critic",
        f"Verdict: {critique['verdict']} -> {critique['decision'].replace('_', ' ')}",
        **critique,
    )
    await ctx.recorder.persist(critique=critique)
    return {
        **updates,
        "findings": findings,
        "plan": new_plan,
        "critique": critique,
        "critic_loops": loops + (1 if research_more else 0),
    }


# ---------------------------------------------------------------------------- writer
async def writer(ctx: RunContext, state: ResearchState) -> dict[str, Any]:
    findings = [f for f in state.get("findings", []) if f.get("supported", True)]
    by_id = {s["id"]: s for s in state.get("sources", [])}
    citation: dict[int, int] = {}
    for f in findings:
        if f["source_id"] in by_id and f["source_id"] not in citation:
            citation[f["source_id"]] = len(citation) + 1
    cited_sources = [
        {**by_id[sid], "id": n, "source_id": sid}
        for sid, n in sorted(citation.items(), key=lambda x: x[1])
    ]
    payload = {
        "question": state["question"],
        "plan": [{"id": p["id"], "question": p["question"]} for p in state["plan"]],
        "findings": [
            {
                "sub_question_id": f["sub_question_id"],
                "claim": f["claim"],
                "citation": citation[f["source_id"]],
            }
            for f in findings
            if f["source_id"] in citation
        ],
        "sources": [{"n": s["id"], "title": s["title"], "url": s["url"]} for s in cited_sources],
        "gaps": (state.get("critique") or {}).get("gaps", []),
    }
    stop_reason = state.get("stop_reason")
    note = None
    if stop_reason == "budget":
        note = (
            "The token budget for this run was reached; this report was compiled from the "
            "evidence gathered before the limit."
        )
    elif stop_reason == "stopped":
        note = "Research was stopped early by the user; coverage may be incomplete."
    markdown: str | None = None
    if stop_reason != "budget" and ctx.budget.remaining >= WRITER_RESERVE_TOKENS:
        try:
            resp = await ctx.call_llm(
                "writer", prompts.WRITER, [Message("user", prompts.wrap_input(payload))]
            )
            markdown = resp.text.strip() + "\n"
            if note:
                lines = markdown.splitlines()
                insert_at = 1 if lines and lines[0].startswith("# ") else 0
                lines[insert_at:insert_at] = ["", f"> **Note:** {note}"]
                markdown = "\n".join(lines) + "\n"
        except (BudgetExceeded, LLMError) as exc:
            await ctx.emit("thought", "writer", f"Falling back to deterministic composition: {exc}")
    if markdown is None:
        if note is None:
            note = "The token budget was too low for the writer model; compiled deterministically."
        markdown = compose_report(payload, note=note)
        await ctx.emit(
            "thought", "writer", "Composed report from structured findings (budget-safe mode)"
        )
    markdown, removed = validate_citations(markdown, set(citation.values()))
    if removed:
        await ctx.emit(
            "thought", "writer", f"Removed {len(removed)} invalid citation(s): {removed}"
        )
    report = markdown.rstrip() + "\n" + sources_section(cited_sources)  # type: ignore[arg-type]
    title = extract_title(report, state["question"])
    await ctx.emit(
        "report",
        "writer",
        f"Report ready with {len(cited_sources)} cited sources",
        title=title,
        chars=len(report),
        sources=len(cited_sources),
    )
    return {"report": report, "title": title, "cited_sources": cited_sources}
