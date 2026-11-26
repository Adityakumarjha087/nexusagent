"""Provider-agnostic LLM interface with tool calling."""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Literal

Role = Literal["user", "assistant", "tool"]


@dataclass(slots=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]  # JSON schema (object)


@dataclass(slots=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(slots=True)
class Message:
    role: Role
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_call_id: str | None = None
    tool_name: str | None = None
    # Opaque provider-native payload so assistant turns (e.g. thinking blocks) can be replayed
    # unchanged on the next request of a tool loop.
    provider_raw: Any = None


@dataclass(slots=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def total(self) -> int:
        return self.input_tokens + self.output_tokens


@dataclass(slots=True)
class LLMRequest:
    system: str
    messages: list[Message]
    agent: str
    tools: list[ToolSpec] = field(default_factory=list)
    json_mode: bool = False
    max_tokens: int = 4096


@dataclass(slots=True)
class LLMResponse:
    text: str
    tool_calls: list[ToolCall]
    usage: Usage
    model: str
    provider_raw: Any = None
    stop_reason: str | None = None


class LLMError(RuntimeError):
    """Raised when a provider call fails irrecoverably."""


class LLMProvider(ABC):
    name: str
    model: str

    @abstractmethod
    async def complete(self, request: LLMRequest) -> LLMResponse:
        """Run one completion turn (may return tool calls)."""

    async def aclose(self) -> None:  # pragma: no cover - default no-op
        return None


_JSON_BLOCK = re.compile(r"```(?:json)?\s*(\{.*?\}|\[.*?\])\s*```", re.DOTALL)


def parse_json_payload(text: str) -> Any:
    """Extract the first JSON object/array from model output (tolerates code fences / prose)."""
    text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    match = _JSON_BLOCK.search(text)
    if match:
        return json.loads(match.group(1))
    for opener, closer in (("{", "}"), ("[", "]")):
        start, end = text.find(opener), text.rfind(closer)
        if start != -1 and end > start:
            try:
                return json.loads(text[start : end + 1])
            except json.JSONDecodeError:
                continue
    raise LLMError("Model did not return valid JSON")


def estimate_tokens(text: str) -> int:
    """Cheap token estimate (~4 chars/token) used by offline providers and budget guards."""
    return max(1, len(text) // 4)
