"""Anthropic Claude provider using the official `anthropic` SDK (tool calling)."""

from __future__ import annotations

import json
from typing import Any

import anthropic
import httpx2

from app.llm.base import LLMError, LLMProvider, LLMRequest, LLMResponse, Message, ToolCall, Usage

DEFAULT_MODEL = "claude-opus-5-5"


def to_anthropic_messages(messages: list[Message]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    pending_results: list[dict[str, Any]] = []

    def flush() -> None:
        if pending_results:
            out.append({"role": "user", "content": list(pending_results)})
            pending_results.clear()

    for msg in messages:
        if msg.role == "tool":
            pending_results.append(
                {"type": "tool_result", "tool_use_id": msg.tool_call_id, "content": msg.content}
            )
            continue
        flush()
        if msg.role == "assistant":
            if msg.provider_raw is not None:
                # Replay native blocks unchanged (keeps thinking blocks valid in tool loops).
                out.append({"role": "assistant", "content": msg.provider_raw})
                continue
            blocks: list[dict[str, Any]] = []
            if msg.content:
                blocks.append({"type": "text", "text": msg.content})
            blocks += [
                {"type": "tool_use", "id": tc.id, "name": tc.name, "input": tc.arguments}
                for tc in msg.tool_calls
            ]
            out.append({"role": "assistant", "content": blocks})
        else:
            out.append({"role": "user", "content": msg.content})
    flush()
    return out


class AnthropicProvider(LLMProvider):
    name = "anthropic"

    def __init__(
        self,
        api_key: str | None,
        model: str | None = None,
        *,
        timeout: float = 120.0,
        http_client: httpx2.AsyncClient | None = None,
        effort: str = "medium",
    ) -> None:
        self.model = model or DEFAULT_MODEL
        self.effort = effort
        self._client = anthropic.AsyncAnthropic(
            api_key=api_key, timeout=timeout, max_retries=2, http_client=http_client
        )

    async def complete(self, request: LLMRequest) -> LLMResponse:
        kwargs: dict[str, Any] = {
            "model": self.model,
            "max_tokens": request.max_tokens,
            "system": request.system,
            "messages": to_anthropic_messages(request.messages),
            "output_config": {"effort": self.effort},
        }
        if request.tools:
            kwargs["tools"] = [
                {"name": t.name, "description": t.description, "input_schema": t.parameters}
                for t in request.tools
            ]
        try:
            response = await self._client.messages.create(**kwargs)
        except anthropic.RateLimitError as exc:
            raise LLMError(f"Anthropic rate limited: {exc.message}") from exc
        except anthropic.APIStatusError as exc:
            raise LLMError(f"Anthropic API error {exc.status_code}: {exc.message}") from exc
        except anthropic.APIConnectionError as exc:
            raise LLMError(f"Anthropic connection error: {exc}") from exc

        if response.stop_reason == "refusal":
            raise LLMError("Anthropic model declined the request (refusal)")
        text_parts: list[str] = []
        calls: list[ToolCall] = []
        for block in response.content:
            if block.type == "text":
                text_parts.append(block.text)
            elif block.type == "tool_use":
                args = (
                    block.input if isinstance(block.input, dict) else json.loads(str(block.input))
                )
                calls.append(ToolCall(id=block.id, name=block.name, arguments=dict(args)))
        raw = [block.to_dict() for block in response.content]
        return LLMResponse(
            text="".join(text_parts),
            tool_calls=calls,
            usage=Usage(response.usage.input_tokens, response.usage.output_tokens),
            model=response.model,
            provider_raw=raw,
            stop_reason=response.stop_reason,
        )

    async def aclose(self) -> None:
        await self._client.close()
