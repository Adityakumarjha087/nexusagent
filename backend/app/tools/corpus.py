"""Offline fixture corpus of web pages used by the fake search & fetch providers."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from html import escape
from pathlib import Path

CORPUS_PATH = Path(__file__).resolve().parent.parent / "fixtures" / "corpus.json"


@dataclass(frozen=True, slots=True)
class CorpusPage:
    url: str
    title: str
    site: str
    published: str
    paragraphs: tuple[str, ...]
    flaky: int = 0
    extra: dict[str, str] = field(default_factory=dict)

    @property
    def text(self) -> str:
        return "\n\n".join(self.paragraphs)

    def to_html(self) -> str:
        """Render a realistic page (nav, ads, footer) so extraction has boilerplate to strip."""
        body = "\n".join(f"<p>{escape(p)}</p>" for p in self.paragraphs)
        return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{escape(self.title)}</title>
<meta name="author" content="{escape(self.site)} staff"><meta name="date" content="{self.published}">
</head><body>
<header><nav><a href="/">Home</a> | <a href="/topics">Topics</a> | <a href="/subscribe">Subscribe</a></nav></header>
<aside class="ad">Advertisement: subscribe to {escape(self.site)} premium for $4.99/month.</aside>
<main><article><h1>{escape(self.title)}</h1>
<p class="byline">By {escape(self.site)} staff, published {self.published}</p>
{body}
</article></main>
<footer><p>Copyright 2026 {escape(self.site)}. All rights reserved. Privacy policy. Cookie settings.</p></footer>
</body></html>"""


@lru_cache
def load_corpus(path: str | None = None) -> tuple[CorpusPage, ...]:
    raw = json.loads(Path(path or CORPUS_PATH).read_text(encoding="utf-8"))
    return tuple(
        CorpusPage(
            url=item["url"],
            title=item["title"],
            site=item.get("site", ""),
            published=item.get("published", ""),
            paragraphs=tuple(item["paragraphs"]),
            flaky=int(item.get("flaky", 0)),
        )
        for item in raw
    )
