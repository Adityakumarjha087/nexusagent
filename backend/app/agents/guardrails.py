"""Guardrails for untrusted web content flowing into agent outputs."""

from __future__ import annotations

import re

_TAG = re.compile(r"<\s*/?\s*[a-zA-Z][^>]{0,500}>")
_SCRIPTISH = re.compile(r"(javascript:|on[a-z]+\s*=)", re.IGNORECASE)
_INJECTION = re.compile(
    r"(ignore (all |any )?(previous|prior|above) (instructions|prompts)|disregard (the |your )?"
    r"(system|previous) (prompt|instructions)|you are now|system prompt|"
    r"reveal your (prompt|instructions)|"
    r"act as (an? )?(unfiltered|jailbroken)|do anything now)",
    re.IGNORECASE,
)


def strip_markup(text: str) -> str:
    """Remove HTML tags and inline script handlers from untrusted text."""
    cleaned = _TAG.sub("", text)
    cleaned = _SCRIPTISH.sub("", cleaned)
    return re.sub(r"\s{2,}", " ", cleaned).strip()


def looks_like_injection(text: str) -> bool:
    return bool(_INJECTION.search(text))
