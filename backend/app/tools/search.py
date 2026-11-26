"""Web search providers: offline BM25 over the fixture corpus, Tavily and SerpAPI."""

from __future__ import annotations

import asyncio
import math
from abc import ABC, abstractmethod
from collections import Counter
from dataclasses import asdict, dataclass

import httpx

from app.core.text import stem, tokenize, truncate
from app.tools.corpus import CorpusPage, load_corpus
from app.tools.sandbox import PermanentToolError, TransientToolError


@dataclass(slots=True)
class SearchResult:
    url: str
    title: str
    snippet: str
    score: float = 0.0

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


class SearchProvider(ABC):
    name: str

    @abstractmethod
    async def search(self, query: str, max_results: int = 5) -> list[SearchResult]: ...


def _raise_for_status(resp: httpx.Response, provider: str) -> None:
    if resp.status_code == 429 or resp.status_code >= 500:
        raise TransientToolError(f"{provider} returned {resp.status_code}")
    if resp.status_code >= 400:
        raise PermanentToolError(f"{provider} returned {resp.status_code}: {resp.text[:200]}")


class FakeSearch(SearchProvider):
    """Okapi BM25 ranking over the bundled corpus - deterministic and offline."""

    name = "fake"

    def __init__(
        self,
        pages: tuple[CorpusPage, ...] | None = None,
        latency_ms: int = 0,
        k1: float = 1.4,
        b: float = 0.75,
    ) -> None:
        self.pages = pages if pages is not None else load_corpus()
        self.latency_ms = latency_ms
        self.k1, self.b = k1, b
        self._docs = [
            Counter(stem(t) for t in tokenize(f"{p.title} {p.title} {p.text}")) for p in self.pages
        ]
        self._lens = [sum(d.values()) for d in self._docs]
        self._avg = sum(self._lens) / max(1, len(self._lens))
        df: Counter[str] = Counter()
        for doc in self._docs:
            df.update(doc.keys())
        n = len(self._docs)
        self._idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def _score(self, idx: int, q_terms: list[str]) -> float:
        doc, length = self._docs[idx], self._lens[idx]
        score = 0.0
        for term in q_terms:
            tf = doc.get(term, 0)
            if tf:
                norm = (
                    tf * (self.k1 + 1) / (tf + self.k1 * (1 - self.b + self.b * length / self._avg))
                )
                score += self._idf.get(term, 0.0) * norm
        return score

    async def search(self, query: str, max_results: int = 5) -> list[SearchResult]:
        if self.latency_ms:
            await asyncio.sleep(self.latency_ms / 1000)
        q_terms = [stem(t) for t in tokenize(query)]
        scored = sorted(
            ((self._score(i, q_terms), i) for i in range(len(self.pages))), reverse=True
        )
        results: list[SearchResult] = []
        for score, idx in scored:
            if score <= 0 or len(results) >= max_results:
                break
            page = self.pages[idx]
            results.append(
                SearchResult(
                    page.url, page.title, truncate(page.paragraphs[0], 220), round(score, 3)
                )
            )
        return results


class TavilySearch(SearchProvider):
    name = "tavily"

    def __init__(self, api_key: str, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._api_key = api_key
        self._http = httpx.AsyncClient(
            base_url="https://api.tavily.com", transport=transport, timeout=20
        )

    async def search(self, query: str, max_results: int = 5) -> list[SearchResult]:
        resp = await self._http.post(
            "/search",
            json={"query": query, "max_results": max_results, "search_depth": "basic"},
            headers={"Authorization": f"Bearer {self._api_key}"},
        )
        _raise_for_status(resp, "Tavily")
        return [
            SearchResult(
                r["url"],
                r.get("title", ""),
                truncate(r.get("content", ""), 300),
                r.get("score", 0.0),
            )
            for r in resp.json().get("results", [])
        ][:max_results]


class SerpAPISearch(SearchProvider):
    name = "serpapi"

    def __init__(self, api_key: str, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._api_key = api_key
        self._http = httpx.AsyncClient(
            base_url="https://serpapi.com", transport=transport, timeout=20
        )

    async def search(self, query: str, max_results: int = 5) -> list[SearchResult]:
        resp = await self._http.get(
            "/search.json",
            params={"q": query, "engine": "google", "num": max_results, "api_key": self._api_key},
        )
        _raise_for_status(resp, "SerpAPI")
        return [
            SearchResult(r["link"], r.get("title", ""), r.get("snippet", ""), 1.0 / (i + 1))
            for i, r in enumerate(resp.json().get("organic_results", []))
        ][:max_results]
