"""Deterministic offline LLM.

It mimics a tool-calling chat model well enough to drive the full agent graph without any
API key or network: it reads the structured ``<input>`` payload each agent sends, and emits
plausible JSON / markdown / tool calls derived *only* from that input. Same input -> same output.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from typing import Any

from app.core.text import overlap_score, split_sentences, terms, truncate
from app.llm.base import (
    LLMProvider,
    LLMRequest,
    LLMResponse,
    Message,
    ToolCall,
    Usage,
    estimate_tokens,
)

_INPUT = re.compile(r"<input>(.*?)</input>", re.DOTALL)
_LEADING = re.compile(
    r"^(please\s+)?(explain|describe|analy[sz]e|compare|summari[sz]e|research|investigate|"
    r"tell me about|what are|what is|what's|how do|how does|how can|how will|why do|why does|"
    r"why is|should|is|are|can|do|does)\s+",
    re.IGNORECASE,
)

FACETS = [
    ("What is {t}, and what background is needed to understand it?", "Establish definitions."),
    (
        "What is the current state of {t}, including leading approaches and players?",
        "Map the landscape.",
    ),
    ("What are the main benefits and opportunities of {t}?", "Identify upside."),
    ("What are the key risks, limitations and criticisms of {t}?", "Surface downsides."),
    ("What does recent evidence and data show about {t}?", "Ground in data."),
    ("What is the outlook for {t}, and what do experts recommend?", "Look ahead."),
]
FACET_ORDER = {2: [1, 3], 3: [0, 1, 3], 4: [0, 1, 3, 4], 5: [0, 1, 2, 3, 4], 6: [0, 1, 2, 3, 4, 5]}


_FRAMING = re.compile(
    r"^(the\s+)?((main|key|potential)\s+)?(current\s+state|state|latest\s+developments|"
    r"recent\s+developments|benefits(\s+and\s+(risks|drawbacks|limitations|costs))?|"
    r"risks(\s+and\s+benefits)?|pros\s+and\s+cons|impact|effects?|outlook|future)\s+(of|in|for|on)\s+",
    re.IGNORECASE,
)


def extract_topic(question: str) -> str:
    topic = question.strip().rstrip("?.! ")
    for _ in range(2):
        topic = _LEADING.sub("", topic)
    topic = re.sub(r"^(the|a|an)\s+", "", topic, flags=re.IGNORECASE)
    topic = _FRAMING.sub("", topic)
    return truncate(topic or question, 120)


def _input_payload(messages: list[Message]) -> dict[str, Any]:
    for msg in messages:
        if msg.role == "user":
            match = _INPUT.search(msg.content)
            if match:
                data: dict[str, Any] = json.loads(match.group(1))
                return data
    return {}


def _call_id(*parts: str) -> str:
    return "call_" + hashlib.sha1("|".join(parts).encode()).hexdigest()[:12]  # noqa: S324


class FakeLLM(LLMProvider):
    name = "fake"

    def __init__(self, model: str = "nexus-fake-1", latency_ms: int = 0) -> None:
        self.model = model
        self.latency_ms = latency_ms
        self.calls: list[LLMRequest] = []

    async def complete(self, request: LLMRequest) -> LLMResponse:
        self.calls.append(request)
        if self.latency_ms:
            await asyncio.sleep(self.latency_ms / 1000)
        handler = {
            "planner": self._planner,
            "researcher": self._researcher,
            "critic": self._critic,
            "writer": self._writer,
        }.get(request.agent, self._generic)
        text, tool_calls = handler(request)
        prompt_text = request.system + "".join(m.content for m in request.messages)
        usage = Usage(
            input_tokens=estimate_tokens(prompt_text) + 20 * len(request.tools),
            output_tokens=estimate_tokens(text + json.dumps([tc.arguments for tc in tool_calls])),
        )
        return LLMResponse(
            text=text,
            tool_calls=tool_calls,
            usage=usage,
            model=self.model,
            stop_reason="tool_use" if tool_calls else "end_turn",
        )

    # ----------------------------------------------------------------- agents
    def _planner(self, request: LLMRequest) -> tuple[str, list[ToolCall]]:
        data = _input_payload(request.messages)
        question: str = data.get("question", "")
        n = max(2, min(6, int(data.get("max_subquestions", 4))))
        topic = extract_topic(question)
        existing: list[dict[str, Any]] = data.get("existing_plan") or []
        guidance: list[str] = data.get("guidance") or []
        subs: list[dict[str, str]] = [
            {"question": item["question"], "rationale": item.get("rationale", "")}
            for item in existing
        ]
        if not subs:
            for idx in FACET_ORDER[n]:
                template, rationale = FACETS[idx]
                subs.append({"question": template.format(t=topic), "rationale": rationale})
        for g in guidance:
            q = f"{g.rstrip('?.')} — specifically for {topic}?"
            if all(s["question"] != q for s in subs):
                subs.append({"question": q, "rationale": "Requested by the user."})
        thought = (
            f"The question centres on '{topic}'. I will break it into {len(subs)} focused "
            "sub-questions covering background, landscape, trade-offs and evidence."
        )
        return json.dumps({"thought": thought, "sub_questions": subs}), []

    def _researcher(self, request: LLMRequest) -> tuple[str, list[ToolCall]]:
        data = _input_payload(request.messages)
        sub_q: str = data.get("sub_question", "")
        per_q = int(data.get("sources_per_question", 3))
        queries: list[str] = data.get("queries") or [sub_q]
        tool_msgs = [m for m in request.messages if m.role == "tool"]
        searched = [m for m in tool_msgs if m.tool_name == "web_search"]
        fetched = [m for m in tool_msgs if m.tool_name == "fetch_page"]

        if not searched:
            calls = [
                ToolCall(_call_id(sub_q, q), "web_search", {"query": q, "max_results": per_q + 2})
                for q in queries[:2]
            ]
            return f"I'll search the web for evidence on: {sub_q}", calls

        if not fetched:
            seen: set[str] = set(data.get("known_urls") or [])
            urls: list[str] = []
            for msg in searched:
                payload = json.loads(msg.content)
                results = payload.get("results", [])
                top = max((float(r.get("score", 0)) for r in results), default=0.0)
                for item in results:
                    url = item["url"]
                    if float(item.get("score", 0)) < 0.4 * top:
                        continue
                    if url not in seen:
                        seen.add(url)
                        urls.append(url)
            urls = urls[:per_q]
            if not urls:
                return json.dumps(
                    {"thought": "Search returned nothing useful.", "findings": []}
                ), []
            calls = [ToolCall(_call_id(sub_q, u), "fetch_page", {"url": u}) for u in urls]
            return f"Found {len(urls)} promising sources; reading them now.", calls

        topic = extract_topic(data.get("main_question") or sub_q)
        findings: list[dict[str, Any]] = []
        for msg in fetched:
            page = json.loads(msg.content)
            if page.get("error") or not page.get("content"):
                continue
            sentences = split_sentences(page["content"])

            specific = terms(sub_q) - terms(topic)

            def relevance(sentence: str, specific: set[str] = specific) -> float:
                hit = len(specific & terms(sentence)) / len(specific) if specific else 0.0
                return 2 * hit + overlap_score(topic, sentence)

            title = str(page.get("title", "")).strip()
            ranked = sorted((x for x in sentences if x != title), key=relevance, reverse=True)
            for sentence in ranked[:2]:
                if overlap_score(topic, sentence) < 0.25:
                    continue
                if specific and not specific & terms(sentence):
                    continue
                findings.append({"claim": sentence, "source_id": page["source_id"]})
        thought = f"Extracted {len(findings)} evidence-backed findings for: {sub_q}"
        return json.dumps({"thought": thought, "findings": findings}), []

    def _critic(self, request: LLMRequest) -> tuple[str, list[ToolCall]]:
        data = _input_payload(request.messages)
        plan: list[dict[str, Any]] = data.get("plan", [])
        findings: list[dict[str, Any]] = data.get("findings", [])
        min_sources = int(data.get("min_sources_per_question", 2))
        gaps = []
        for item in plan:
            supported = {
                f["source_id"]
                for f in findings
                if f["sub_question_id"] == item["id"] and f.get("support_score", 1) >= 0.5
            }
            if len(supported) < min_sources:
                gaps.append(
                    {
                        "sub_question_id": item["id"],
                        "reason": f"Only {len(supported)} well-supported source(s); "
                        f"need {min_sources}.",
                        "follow_up_query": f"{extract_topic(item['question'])} evidence studies",
                    }
                )
        unsupported = [f["id"] for f in findings if f.get("support_score", 1) < 0.35]
        verdict = "needs_more" if gaps else "sufficient"
        thought = f"Reviewed {len(findings)} findings across {len(plan)} sub-questions. " + (
            f"{len(gaps)} coverage gap(s) found." if gaps else "Coverage looks sufficient."
        )
        payload = {
            "thought": thought,
            "verdict": verdict,
            "gaps": gaps,
            "unsupported_claim_ids": unsupported,
        }
        return json.dumps(payload), []

    def _writer(self, request: LLMRequest) -> tuple[str, list[ToolCall]]:
        from app.agents.report import compose_report

        return compose_report(_input_payload(request.messages)), []

    def _generic(self, request: LLMRequest) -> tuple[str, list[ToolCall]]:
        last = request.messages[-1].content if request.messages else ""
        return f"Acknowledged: {truncate(last, 200)}", []
