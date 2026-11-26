"""RunContext: everything a node needs (LLM, tools, memory, budget, events, control, tracing)."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any

from app.agents.state import DepthConfig, ResearchState, Source
from app.core.logging import get_logger
from app.core.text import truncate
from app.llm.base import LLMProvider, LLMRequest, LLMResponse, Message, ToolSpec
from app.llm.pricing import cost_usd
from app.memory.store import MemoryStore
from app.services.bus import ControlChannel
from app.services.recorder import RunRecorder
from app.services.tracing import Tracer, now_iso
from app.tools.fetch import PageFetcher
from app.tools.sandbox import ToolBlockedError, ToolError, ToolSandbox, UrlPolicy
from app.tools.search import SearchProvider

log = get_logger(__name__)


class BudgetExceeded(Exception):
    """Raised when an LLM call is attempted after the token budget is spent."""


@dataclass(slots=True)
class BudgetTracker:
    limit: int
    used_input: int = 0
    used_output: int = 0

    @property
    def used(self) -> int:
        return self.used_input + self.used_output

    @property
    def remaining(self) -> int:
        return max(0, self.limit - self.used)

    @property
    def exhausted(self) -> bool:
        return self.used >= self.limit

    def add(self, input_tokens: int, output_tokens: int) -> None:
        self.used_input += input_tokens
        self.used_output += output_tokens


@dataclass(slots=True)
class SourceRegistry:
    """Assigns stable numeric ids to fetched URLs within a run."""

    sources: list[Source] = field(default_factory=list)

    def get(self, url: str) -> Source | None:
        return next((s for s in self.sources if s["url"] == url), None)

    def add(self, url: str, title: str, snippet: str, published: str | None) -> Source:
        existing = self.get(url)
        if existing:
            return existing
        source: Source = {
            "id": len(self.sources) + 1,
            "url": url,
            "title": title,
            "snippet": snippet,
            "published": published,
        }
        self.sources.append(source)
        return source


@dataclass
class RunContext:
    run_id: str
    owner_id: str
    llm: LLMProvider
    search: SearchProvider
    fetcher: PageFetcher
    sandbox: ToolSandbox
    policy: UrlPolicy
    memory: MemoryStore
    recorder: RunRecorder
    control: ControlChannel
    tracer: Tracer
    budget: BudgetTracker
    depth: DepthConfig
    max_output_tokens: int = 4096
    max_page_chars: int = 20000
    status: str = "queued"

    async def set_status(self, status: str, message: str = "", **data: Any) -> None:
        if status == self.status:
            return
        self.status = status
        await self.recorder.persist(status=status)
        await self.emit(
            "run_status",
            None,
            message or f"Run is {status.replace('_', ' ')}",
            status=status,
            **data,
        )

    # ------------------------------------------------------------------ events
    async def emit(
        self, type_: str, agent: str | None = None, message: str = "", **data: Any
    ) -> None:
        await self.recorder.emit(type_, agent=agent, message=message, data=data)

    # ----------------------------------------------------------------- control
    async def poll_control(self, state: ResearchState) -> dict[str, Any]:
        """Apply pending user commands; returns state updates."""
        updates: dict[str, Any] = {}
        for command in await self.control.drain(self.run_id):
            action = command.get("action")
            if action == "cancel":
                updates["stop_reason"] = "cancelled"
                await self.emit("control", message="Run cancelled by user", action="cancel")
            elif action == "stop" and updates.get("stop_reason") != "cancelled":
                updates["stop_reason"] = "stopped"
                await self.emit(
                    "control",
                    message="Stop requested: writing report from gathered evidence",
                    action="stop",
                )
            elif action == "redirect" and command.get("message"):
                guidance = list(updates.get("guidance", state.get("guidance", [])))
                guidance.append(str(command["message"]))
                updates["guidance"] = guidance
                updates["replan"] = True
                await self.emit(
                    "control",
                    message=f"Redirected: {command['message']}",
                    action="redirect",
                    guidance=command["message"],
                )
        if (
            self.budget.exhausted
            and not updates.get("stop_reason")
            and not state.get("stop_reason")
        ):
            updates["stop_reason"] = "budget"
        return updates

    # --------------------------------------------------------------------- LLM
    async def call_llm(
        self,
        agent: str,
        system: str,
        messages: list[Message],
        *,
        tools: list[ToolSpec] | None = None,
        json_mode: bool = False,
    ) -> LLMResponse:
        if self.budget.exhausted:
            raise BudgetExceeded(f"Token budget of {self.budget.limit} exhausted")
        start_iso, started = now_iso(), time.perf_counter()
        request = LLMRequest(
            system=system,
            messages=messages,
            agent=agent,
            tools=tools or [],
            json_mode=json_mode,
            max_tokens=min(self.max_output_tokens, max(256, self.budget.remaining)),
        )
        ok = True
        try:
            response = await self.llm.complete(request)
        except Exception:
            ok = False
            raise
        finally:
            latency_ms = int((time.perf_counter() - started) * 1000)
            if not ok:
                await self.recorder.record_step(
                    agent=agent,
                    kind="llm",
                    name="completion",
                    model=self.llm.model,
                    latency_ms=latency_ms,
                    ok=False,
                )
        cost = cost_usd(
            self.llm.name, response.model, response.usage.input_tokens, response.usage.output_tokens
        )
        self.budget.add(response.usage.input_tokens, response.usage.output_tokens)
        await self.recorder.record_step(
            agent=agent,
            kind="llm",
            name="completion",
            model=response.model,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
            cost_usd=cost,
            latency_ms=latency_ms,
        )
        self.tracer.generation(
            self.run_id,
            f"{agent}.llm",
            model=response.model,
            start=start_iso,
            end=now_iso(),
            input=[{"role": m.role, "content": truncate(m.content, 2000)} for m in messages],
            output={
                "text": truncate(response.text, 4000),
                "tool_calls": [
                    {"name": t.name, "arguments": t.arguments} for t in response.tool_calls
                ],
            },
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
            cost_usd=cost,
        )
        await self.emit(
            "llm_call",
            agent,
            f"{response.usage.total} tokens in {latency_ms} ms",
            model=response.model,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
            cost_usd=cost,
            latency_ms=latency_ms,
            budget_used=self.budget.used,
            budget_limit=self.budget.limit,
        )
        return response

    # ------------------------------------------------------------------- tools
    async def call_tool(
        self, agent: str, name: str, arguments: dict[str, Any], registry: SourceRegistry
    ) -> dict[str, Any]:
        await self.emit(
            "tool_call",
            agent,
            f"{name}({json.dumps(arguments)[:200]})",
            tool=name,
            arguments=arguments,
        )
        start_iso, started = now_iso(), time.perf_counter()

        async def on_retry(attempt: int, delay: float, exc: Exception) -> None:
            await self.emit(
                "tool_retry",
                agent,
                f"{name} attempt {attempt} failed ({exc}); retrying in {delay:.2f}s",
                tool=name,
                attempt=attempt,
                delay_s=round(delay, 3),
                error=str(exc),
            )

        ok = True
        try:
            if name == "web_search":
                result = await self._web_search(agent, arguments, on_retry)
            elif name == "fetch_page":
                result = await self._fetch_page(agent, arguments, registry, on_retry)
            else:
                result = {"error": f"Unknown tool '{name}'"}
                ok = False
        except ToolBlockedError as exc:
            ok = False
            result = {"error": f"blocked: {exc}"}
            await self.emit("tool_blocked", agent, str(exc), tool=name, arguments=arguments)
        except ToolError as exc:
            ok = False
            result = {"error": str(exc)}
        latency_ms = int((time.perf_counter() - started) * 1000)
        await self.recorder.record_step(
            agent=agent, kind="tool", name=name, latency_ms=latency_ms, ok=ok
        )
        self.tracer.span(
            self.run_id,
            f"tool.{name}",
            start=start_iso,
            end=now_iso(),
            input=arguments,
            output=_summarize_result(result),
            level="DEFAULT" if ok else "WARNING",
        )
        await self.emit(
            "tool_result",
            agent,
            _describe_result(name, result),
            tool=name,
            ok=ok,
            latency_ms=latency_ms,
            result=_summarize_result(result),
        )
        return result

    async def _web_search(
        self, agent: str, arguments: dict[str, Any], on_retry: Any
    ) -> dict[str, Any]:
        query = str(arguments.get("query", "")).strip()
        if not query:
            return {"error": "query is required"}
        max_results = int(arguments.get("max_results") or self.depth.sources_per_question + 2)
        results = await self.sandbox.run(
            lambda: self.search.search(query, max_results=min(max_results, 10)), on_retry=on_retry
        )
        allowed = []
        for r in results:
            if self.policy.is_allowed(r.url):
                allowed.append(r.to_dict())
            else:
                await self.emit(
                    "tool_blocked",
                    agent,
                    f"Filtered search result {r.url} (URL policy)",
                    tool="web_search",
                    url=r.url,
                )
        return {"query": query, "results": allowed}

    async def _fetch_page(
        self, agent: str, arguments: dict[str, Any], registry: SourceRegistry, on_retry: Any
    ) -> dict[str, Any]:
        url = str(arguments.get("url", "")).strip()
        self.policy.check(url)
        existing = registry.get(url)
        page = await self.sandbox.run(lambda: self.fetcher.fetch(url), on_retry=on_retry)
        content = truncate(page.content, self.max_page_chars)
        source = existing or registry.add(url, page.title, truncate(content, 240), page.published)
        if existing is None:
            chunks = await self.memory.add(self.run_id, source["id"], content)
            await self.emit(
                "memory",
                agent,
                f"Stored {chunks} chunks from source [{source['id']}]",
                source_id=source["id"],
                chunks=chunks,
            )
        return {
            "source_id": source["id"],
            "url": source["url"],
            "title": source["title"],
            "content": truncate(content, 4000),
        }


def _summarize_result(result: dict[str, Any]) -> dict[str, Any]:
    if "results" in result:
        return {"results": [{"url": r["url"], "title": r["title"]} for r in result["results"]]}
    if "content" in result:
        return {
            "source_id": result["source_id"],
            "url": result["url"],
            "title": result["title"],
            "chars": len(result["content"]),
        }
    return result


def _describe_result(name: str, result: dict[str, Any]) -> str:
    if "error" in result:
        return f"{name} failed: {result['error']}"
    if name == "web_search":
        return f"{len(result['results'])} results for '{result['query']}'"
    return f"Read [{result['source_id']}] {result['title']}"
