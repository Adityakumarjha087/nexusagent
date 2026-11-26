import json

import httpx
import httpx2
import pytest

from app.core.config import get_settings
from app.llm.anthropic_provider import AnthropicProvider, to_anthropic_messages
from app.llm.base import LLMError, LLMRequest, Message, ToolCall, ToolSpec, parse_json_payload
from app.llm.factory import build_llm
from app.llm.fake import FakeLLM, extract_topic
from app.llm.openai_provider import OpenAIProvider
from app.llm.pricing import cost_usd
from app.llm.rest_providers import GeminiProvider, OllamaProvider

TOOL = ToolSpec(
    "web_search", "Search", {"type": "object", "properties": {"query": {"type": "string"}}}
)


def _tool_conversation() -> list[Message]:
    return [
        Message("user", "find batteries"),
        Message(
            "assistant",
            "searching",
            tool_calls=[
                ToolCall("t1", "web_search", {"query": "b"}),
                ToolCall("t2", "web_search", {"query": "c"}),
            ],
        ),
        Message("tool", '{"results": []}', tool_call_id="t1", tool_name="web_search"),
        Message("tool", '{"results": []}', tool_call_id="t2", tool_name="web_search"),
    ]


def test_parse_json_payload_variants():
    assert parse_json_payload('{"a": 1}') == {"a": 1}
    assert parse_json_payload('Sure!\n```json\n{"a": 2}\n```') == {"a": 2}
    assert parse_json_payload('prefix {"a": 3} suffix') == {"a": 3}
    assert parse_json_payload("[1, 2]") == [1, 2]
    with pytest.raises(LLMError):
        parse_json_payload("no json here")


def test_pricing():
    assert cost_usd("anthropic", "claude-opus-5-5", 1_000_000, 1_000_000) == 24.0
    assert cost_usd("anthropic", "unknown-model", 1_000_000, 0) == 4.0
    assert cost_usd("ollama", "llama3", 10_000, 10_000) == 0.0


def test_extract_topic():
    assert (
        extract_topic("What is the current state of solid-state batteries?")
        == "solid-state batteries"
    )
    assert (
        extract_topic("How does remote work affect productivity?")
        == "remote work affect productivity"
    )


async def test_fake_llm_is_deterministic():
    from app.agents.prompts import wrap_input

    req = LLMRequest(
        system="s",
        agent="planner",
        messages=[
            Message("user", wrap_input({"question": "What are AI agents?", "max_subquestions": 3}))
        ],
    )
    a, b = await FakeLLM().complete(req), await FakeLLM().complete(req)
    assert a.text == b.text
    assert len(json.loads(a.text)["sub_questions"]) == 3
    assert a.usage.input_tokens > 0 and a.usage.output_tokens > 0
    generic = await FakeLLM().complete(
        LLMRequest(system="", agent="other", messages=[Message("user", "hi")])
    )
    assert generic.text.startswith("Acknowledged")


def test_to_anthropic_messages_merges_parallel_tool_results():
    out = to_anthropic_messages(_tool_conversation())
    assert [m["role"] for m in out] == ["user", "assistant", "user"]
    assert [b["type"] for b in out[1]["content"]] == ["text", "tool_use", "tool_use"]
    assert [b["tool_use_id"] for b in out[2]["content"]] == ["t1", "t2"]
    raw = [{"type": "thinking", "thinking": "", "signature": "sig"}]
    replayed = to_anthropic_messages(
        [Message("user", "x"), Message("assistant", "", provider_raw=raw)]
    )
    assert replayed[1]["content"] == raw


async def test_anthropic_provider_with_mock_transport():
    seen: dict = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen["body"] = json.loads(request.content)
        seen["key"] = request.headers.get("x-api-key") or request.headers.get("authorization", "")
        return httpx2.Response(
            200,
            json={
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": "claude-opus-5-5",
                "content": [
                    {"type": "text", "text": "Let me search."},
                    {
                        "type": "tool_use",
                        "id": "toolu_1",
                        "name": "web_search",
                        "input": {"query": "solid-state"},
                    },
                ],
                "stop_reason": "tool_use",
                "stop_sequence": None,
                "usage": {"input_tokens": 120, "output_tokens": 30},
            },
        )

    client = httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
    provider = AnthropicProvider("sk-test", http_client=client)
    resp = await provider.complete(
        LLMRequest(system="sys", agent="researcher", messages=_tool_conversation(), tools=[TOOL])
    )
    assert seen["key"].endswith("sk-test")
    body = seen["body"]
    assert body["model"] == "claude-opus-5-5"
    assert body["system"] == "sys"
    assert body["tools"][0]["input_schema"]["type"] == "object"
    assert "temperature" not in body
    assert resp.text == "Let me search."
    assert resp.tool_calls[0].arguments == {"query": "solid-state"}
    assert resp.usage.input_tokens == 120 and resp.usage.output_tokens == 30
    assert resp.provider_raw[1]["type"] == "tool_use"
    await provider.aclose()


async def test_anthropic_provider_errors_are_wrapped():
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            400,
            json={"type": "error", "error": {"type": "invalid_request_error", "message": "bad"}},
        )

    provider = AnthropicProvider(
        "k", http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
    )
    with pytest.raises(LLMError, match="400"):
        await provider.complete(LLMRequest(system="s", agent="x", messages=[Message("user", "hi")]))


async def test_openai_provider_with_mock_transport():
    seen: dict = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen["body"] = json.loads(request.content)
        return httpx2.Response(
            200,
            json={
                "id": "c1",
                "object": "chat.completion",
                "created": 1,
                "model": "gpt-4o-mini",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "tool_calls",
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {
                                        "name": "web_search",
                                        "arguments": '{"query": "x"}',
                                    },
                                }
                            ],
                        },
                    }
                ],
                "usage": {"prompt_tokens": 50, "completion_tokens": 10, "total_tokens": 60},
            },
        )

    provider = OpenAIProvider(
        "sk-o", http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
    )
    resp = await provider.complete(
        LLMRequest(system="sys", agent="researcher", messages=_tool_conversation(), tools=[TOOL])
    )
    msgs = seen["body"]["messages"]
    assert msgs[0] == {"role": "system", "content": "sys"}
    assert msgs[2]["tool_calls"][0]["function"]["name"] == "web_search"
    assert msgs[3]["role"] == "tool"
    assert resp.tool_calls[0].arguments == {"query": "x"}
    assert resp.usage.total == 60
    json_req = LLMRequest(
        system="s", agent="planner", messages=[Message("user", "x")], json_mode=True
    )
    await provider.complete(json_req)
    assert seen["body"]["response_format"] == {"type": "json_object"}


async def test_gemini_and_ollama_providers():
    def gemini(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["tools"][0]["functionDeclarations"][0]["name"] == "web_search"
        assert request.headers["x-goog-api-key"] == "g-key"
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"text": "ok"},
                                {"functionCall": {"name": "web_search", "args": {"query": "q"}}},
                            ]
                        }
                    }
                ],
                "usageMetadata": {"promptTokenCount": 7, "candidatesTokenCount": 3},
            },
        )

    g = GeminiProvider("g-key", transport=httpx.MockTransport(gemini))
    resp = await g.complete(
        LLMRequest(system="s", agent="r", messages=_tool_conversation(), tools=[TOOL])
    )
    assert resp.text == "ok" and resp.tool_calls[0].name == "web_search" and resp.usage.total == 10

    def ollama(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["format"] == "json"
        return httpx.Response(
            200,
            json={
                "message": {
                    "content": '{"a": 1}',
                    "tool_calls": [
                        {"function": {"name": "web_search", "arguments": '{"query": "z"}'}}
                    ],
                },
                "prompt_eval_count": 4,
                "eval_count": 2,
            },
        )

    o = OllamaProvider("http://ollama:11434", transport=httpx.MockTransport(ollama))
    resp = await o.complete(
        LLMRequest(system="s", agent="p", messages=[Message("user", "x")], json_mode=True)
    )
    assert resp.tool_calls[0].arguments == {"query": "z"} and resp.usage.total == 6
    failing = OllamaProvider(
        "http://o", transport=httpx.MockTransport(lambda r: httpx.Response(500))
    )
    with pytest.raises(LLMError):
        await failing.complete(LLMRequest(system="s", agent="p", messages=[Message("user", "x")]))
    with pytest.raises(LLMError):
        GeminiProvider(None)


def test_factory_selects_provider_and_validates_keys():
    settings = get_settings()
    assert build_llm(settings).name == "fake"
    with pytest.raises(LLMError):
        build_llm(
            settings.model_copy(update={"llm_provider": "anthropic", "anthropic_api_key": None})
        )
    with pytest.raises(LLMError):
        build_llm(settings.model_copy(update={"llm_provider": "openai", "openai_api_key": None}))
    p = build_llm(
        settings.model_copy(update={"llm_provider": "anthropic", "anthropic_api_key": "k"})
    )
    assert p.name == "anthropic" and p.model == "claude-opus-5-5"
    assert (
        build_llm(
            settings.model_copy(update={"llm_provider": "openai", "openai_api_key": "k"})
        ).name
        == "openai"
    )
    assert build_llm(settings.model_copy(update={"llm_provider": "ollama"})).name == "ollama"
    assert (
        build_llm(
            settings.model_copy(update={"llm_provider": "gemini", "gemini_api_key": "k"})
        ).name
        == "gemini"
    )
