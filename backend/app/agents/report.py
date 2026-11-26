"""Report composition helpers: deterministic composer, citation validation, sources section."""

from __future__ import annotations

import re
from typing import Any

from app.agents.state import Source
from app.core.text import terms

_CITE = re.compile(r"\[(\d{1,3})\]")


def _topic(question: str) -> str:
    from app.llm.fake import extract_topic

    return extract_topic(question)


def compose_report(payload: dict[str, Any], *, note: str | None = None) -> str:
    """Build a markdown report purely from structured findings (no LLM).

    Used by the offline LLM and as the graceful-degradation path when the token budget is spent.
    """
    question: str = payload.get("question", "")
    plan: list[dict[str, Any]] = payload.get("plan", [])
    findings: list[dict[str, Any]] = payload.get("findings", [])
    gaps: list[dict[str, Any]] = payload.get("gaps", [])
    topic = _topic(question)
    lines = [f"# {topic[:1].upper() + topic[1:]}: Research Report", ""]
    if note:
        lines += [f"> **Note:** {note}", ""]
    lines += ["## Executive Summary", ""]
    summary_bits = []
    for item in plan:
        first = next((f for f in findings if f["sub_question_id"] == item["id"]), None)
        if first:
            summary_bits.append(f"{first['claim'].rstrip('.')} [{first['citation']}].")
    lines += [
        f"This report investigates: *{question.strip()}* "
        + (" ".join(summary_bits[:3]) if summary_bits else "Little reliable evidence was found."),
        "",
    ]
    for item in plan:
        lines += [f"## {item['question']}", ""]
        section = [f for f in findings if f["sub_question_id"] == item["id"]]
        if not section:
            lines += ["_No reliable sources were found for this sub-question._", ""]
            continue
        sentences = [f"{f['claim'].rstrip('.')} [{f['citation']}]." for f in section]
        for i in range(0, len(sentences), 3):
            lines += [" ".join(sentences[i : i + 3]), ""]
    if gaps:
        lines += ["## Limitations and Open Questions", ""]
        lines += [f"- {g['reason']}" for g in gaps]
        lines.append("")
    lines += ["## Conclusion", ""]
    key_terms = sorted(terms(topic))[:6]
    n_sources = len({f["citation"] for f in findings})
    lines.append(
        f"Across {n_sources} sources, the evidence on {topic} is synthesised above "
        f"(key themes: {', '.join(key_terms) or 'n/a'}). Claims are cited inline; consult the "
        "source list for full context."
    )
    return "\n".join(lines).strip() + "\n"


def validate_citations(markdown: str, valid: set[int]) -> tuple[str, list[int]]:
    """Strip citations that do not reference a known source. Returns (markdown, removed)."""
    removed: list[int] = []

    def _sub(match: re.Match[str]) -> str:
        n = int(match.group(1))
        if n in valid:
            return match.group(0)
        removed.append(n)
        return ""

    cleaned = _CITE.sub(_sub, markdown)
    return cleaned, removed


def cited_numbers(markdown: str) -> list[int]:
    return [int(n) for n in _CITE.findall(markdown)]


def sources_section(sources: list[Source]) -> str:
    lines = ["", "## Sources", ""]
    for s in sources:
        date = f" ({s['published']})" if s.get("published") else ""
        lines.append(f"{s['id']}. [{s['title'] or s['url']}]({s['url']}){date}")
    return "\n".join(lines) + "\n"


def extract_title(markdown: str, fallback: str) -> str:
    for line in markdown.splitlines():
        if line.startswith("# "):
            return line[2:].strip()[:300]
    return fallback[:300]
