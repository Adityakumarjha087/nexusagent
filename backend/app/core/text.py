"""Lightweight, dependency-free text utilities (tokenizing, sentence splitting, overlap)."""

from __future__ import annotations

import re

_WORD = re.compile(r"[a-z0-9][a-z0-9\-]*")
_SENT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")

STOPWORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "been",
        "being",
        "but",
        "by",
        "can",
        "could",
        "did",
        "do",
        "does",
        "for",
        "from",
        "had",
        "has",
        "have",
        "how",
        "i",
        "if",
        "in",
        "into",
        "is",
        "it",
        "its",
        "itself",
        "just",
        "may",
        "me",
        "more",
        "most",
        "my",
        "no",
        "not",
        "of",
        "on",
        "or",
        "our",
        "out",
        "over",
        "own",
        "same",
        "should",
        "so",
        "some",
        "such",
        "than",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "through",
        "to",
        "too",
        "under",
        "up",
        "very",
        "was",
        "we",
        "were",
        "what",
        "when",
        "where",
        "which",
        "while",
        "who",
        "whom",
        "why",
        "will",
        "with",
        "would",
        "you",
        "your",
        "about",
        "after",
        "again",
        "against",
        "all",
        "also",
        "any",
        "because",
        "before",
        "below",
        "between",
        "both",
        "during",
        "each",
        "few",
        "further",
        "here",
        "once",
        "only",
        "other",
        "off",
        "s",
        "t",
        "until",
        "vs",
        "via",
        "versus",
        "key",
        "main",
        "current",
        "recent",
        "including",
        "regarding",
        "context",
        "understand",
        "needed",
        "what's",
        "whats",
    ]
)


def tokenize(text: str) -> list[str]:
    return [t for t in _WORD.findall(text.lower()) if t not in STOPWORDS and len(t) > 1]


def stem(token: str) -> str:
    for suffix in ("ations", "ation", "ings", "ing", "ies", "es", "s", "ed", "ly"):
        if len(token) > len(suffix) + 3 and token.endswith(suffix):
            return token[: -len(suffix)]
    return token


def terms(text: str) -> set[str]:
    return {stem(t) for t in tokenize(text)}


def split_sentences(text: str) -> list[str]:
    """Split into sentences; paragraph/line breaks are hard boundaries."""
    out: list[str] = []
    for block in re.split(r"\n+", text):
        for part in _SENT.split(re.sub(r"\s+", " ", block).strip()):
            part = part.strip()
            if len(part) > 25 and part[-1:] in ".!?\"')":
                out.append(part)
    return out


def overlap_score(query: str, text: str) -> float:
    """Fraction of query terms present in text (0..1)."""
    q = terms(query)
    if not q:
        return 0.0
    return len(q & terms(text)) / len(q)


def support_score(claim: str, evidence: str) -> float:
    """How well `evidence` lexically supports `claim` (fraction of claim terms covered)."""
    return overlap_score(claim, evidence)


def truncate(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"
