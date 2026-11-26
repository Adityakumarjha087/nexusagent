"""Gemini and Ollama providers over their REST APIs (no extra SDK dependencies)."""

from __future__ import annotations

import json
import uuid
from typing import Any

import httpx

from app.llm.base import LLMError, LLMProvider, LLMRequest, LLMResponse, ToolCall, Usage


class GeminiProvider(LLMProvider):
    name = "gemini"
    base_url = "https://generativelanguage.googleapis.com/v1beta"

    def __init__(
        self,
        api_key: str | None,
        model: str | None = None,
        *,
        timeout: float = 120.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not api_key:
            raise LLMError("GEMINI_API_KEY is required for the gemini provider")
        self.model = model or "gemini-2.5-flash"
        self._api_key = api_key
        self._http = httpx.AsyncClient(timeout=timeout, transport=transport)

    def _contents(self, request: LLMRequest) -> list[dict[str, Any]]:
        contents: list[dict[str, Any]] = []
        for msg in request.messages:
            if msg.role == "user":
                contents.append({"role": "user", "parts": [{"text": msg.content}]})
            elif msg.role == "assistant":
                parts: list[dict[str, Any]] = []
                if msg.content:
                    parts.append({"text": msg.content})
                parts += [
                    {"functionCall": {"name": tc.name, "args": tc.arguments}}
                    for tc in msg.tool_calls
                ]
                contents.append({"role": "model", "parts": parts})
            else:
                contents.append(
                    {
                        "role": "user",
                        "parts": [
                            {
                                "functionResponse": {
                                    "name": msg.tool_name,
                                    "response": {"content": msg.content},
                                }
                            }
                        ],
                    }
                )
        return contents

    async def complete(self, request: LLMRequest) -> LLMResponse:
        body: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": request.system}]},
            "contents": self._contents(request),
            "generationConfig": {"maxOutputTokens": request.max_tokens},
        }
        if request.tools:
            body["tools"] = [
                {
                    "functionDeclarations": [
                        {"name": t.name, "description": t.description, "parameters": t.parameters}
                        for t in request.tools
                    ]
                }
            ]
        elif request.json_mode:
            body["generationConfig"]["responseMimeType"] = "application/json"
        url = f"{self.base_url}/models/{self.model}:generateContent"
        resp = await self._http.post(url, json=body, headers={"x-goog-api-key": self._api_key})
        if resp.status_code >= 400:
            raise LLMError(f"Gemini API error {resp.status_code}: {resp.text[:300]}")
        data = resp.json()
        parts = data["candidates"][0]["content"].get("parts", [])
        text = "".join(p.get("text", "") for p in parts)
        calls = [
            ToolCall(
                id=f"call_{uuid.uuid4().hex[:10]}",
                name=p["functionCall"]["name"],
                arguments=p["functionCall"].get("args", {}),
            )
            for p in parts
            if "functionCall" in p
        ]
        meta = data.get("usageMetadata", {})
        return LLMResponse(
            text=text,
            tool_calls=calls,
            usage=Usage(meta.get("promptTokenCount", 0), meta.get("candidatesTokenCount", 0)),
            model=self.model,
        )

    async def aclose(self) -> None:
        await self._http.aclose()


class OllamaProvider(LLMProvider):
    name = "ollama"

    def __init__(
        self,
        base_url: str,
        model: str | None = None,
        *,
        timeout: float = 300.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.model = model or "llama3.1"
        self._http = httpx.AsyncClient(base_url=base_url, timeout=timeout, transport=transport)

    async def complete(self, request: LLMRequest) -> LLMResponse:
        messages: list[dict[str, Any]] = [{"role": "system", "content": request.system}]
        for msg in request.messages:
            if msg.role == "assistant":
                messages.append(
                    {
                        "role": "assistant",
                        "content": msg.content,
                        "tool_calls": [
                            {"function": {"name": tc.name, "arguments": tc.arguments}}
                            for tc in msg.tool_calls
                        ],
                    }
                )
            else:
                messages.append({"role": msg.role, "content": msg.content})
        body: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "options": {"num_predict": request.max_tokens},
        }
        if request.tools:
            body["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": t.parameters,
                    },
                }
                for t in request.tools
            ]
        elif request.json_mode:
            body["format"] = "json"
        try:
            resp = await self._http.post("/api/chat", json=body)
        except httpx.HTTPError as exc:
            raise LLMError(f"Ollama connection error: {exc}") from exc
        if resp.status_code >= 400:
            raise LLMError(f"Ollama error {resp.status_code}: {resp.text[:300]}")
        data = resp.json()
        message = data.get("message", {})
        calls = []
        for tc in message.get("tool_calls") or []:
            args = tc["function"].get("arguments", {})
            if isinstance(args, str):
                args = json.loads(args or "{}")
            calls.append(
                ToolCall(
                    id=f"call_{uuid.uuid4().hex[:10]}", name=tc["function"]["name"], arguments=args
                )
            )
        return LLMResponse(
            text=message.get("content", ""),
            tool_calls=calls,
            usage=Usage(data.get("prompt_eval_count", 0), data.get("eval_count", 0)),
            model=self.model,
        )

    async def aclose(self) -> None:
        await self._http.aclose()
