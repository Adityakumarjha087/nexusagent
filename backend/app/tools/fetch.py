"""Page fetchers with trafilatura-based main-content extraction."""

from __future__ import annotations

import asyncio
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass

import httpx
import trafilatura

from app.tools.corpus import CorpusPage, load_corpus
from app.tools.sandbox import PermanentToolError, TransientToolError

_TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)


@dataclass(slots=True)
class FetchedPage:
    url: str
    title: str
    content: str
    published: str | None = None


def extract_main_text(html: str, url: str | None = None) -> tuple[str, str]:
    """Return (title, main_text) using trafilatura; strips nav/ads/footers."""
    text = trafilatura.extract(
        html, url=url, include_comments=False, include_tables=False, favor_precision=True
    )
    match = _TITLE.search(html)
    title = re.sub(r"\s+", " ", match.group(1)).strip() if match else ""
    return title, (text or "").strip()


class PageFetcher(ABC):
    name: str

    @abstractmethod
    async def fetch(self, url: str) -> FetchedPage: ...


class FakeFetcher(PageFetcher):
    """Serves pages from the corpus. Pages marked `flaky: n` fail transiently n times first."""

    name = "fake"

    def __init__(self, pages: tuple[CorpusPage, ...] | None = None, latency_ms: int = 0) -> None:
        self._pages = {p.url: p for p in (pages if pages is not None else load_corpus())}
        self._failures: dict[str, int] = {}
        self.latency_ms = latency_ms

    async def fetch(self, url: str) -> FetchedPage:
        if self.latency_ms:
            await asyncio.sleep(self.latency_ms / 1000)
        page = self._pages.get(url)
        if page is None:
            raise PermanentToolError(f"404 Not Found: {url}")
        seen = self._failures.get(url, 0)
        if seen < page.flaky:
            self._failures[url] = seen + 1
            raise TransientToolError("503 Service Unavailable (simulated flaky host)")
        title, text = await asyncio.to_thread(extract_main_text, page.to_html(), url)
        return FetchedPage(
            url=url, title=title or page.title, content=text, published=page.published
        )


class HttpFetcher(PageFetcher):
    name = "http"

    def __init__(
        self, max_bytes: int = 3_000_000, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self.max_bytes = max_bytes
        self._http = httpx.AsyncClient(
            follow_redirects=True,
            timeout=20,
            transport=transport,
            headers={"User-Agent": "NexusAgentBot/0.1 (+research assistant)"},
        )

    async def fetch(self, url: str) -> FetchedPage:
        resp = await self._http.get(url)
        if resp.status_code == 429 or resp.status_code >= 500:
            raise TransientToolError(f"{resp.status_code} from {url}")
        if resp.status_code >= 400:
            raise PermanentToolError(f"{resp.status_code} from {url}")
        ctype = resp.headers.get("content-type", "")
        if "html" not in ctype and "text" not in ctype:
            raise PermanentToolError(f"Unsupported content type '{ctype}'")
        html = resp.content[: self.max_bytes].decode(resp.encoding or "utf-8", errors="replace")
        title, text = await asyncio.to_thread(extract_main_text, html, url)
        if not text:
            raise PermanentToolError("No extractable main content")
        return FetchedPage(url=str(resp.url), title=title, content=text)
