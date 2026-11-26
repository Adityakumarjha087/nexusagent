import asyncio
import json

import httpx
import pytest

from app.tools.corpus import load_corpus
from app.tools.fetch import FakeFetcher, HttpFetcher, extract_main_text
from app.tools.sandbox import (
    PermanentToolError,
    ToolBlockedError,
    ToolSandbox,
    TransientToolError,
    UrlPolicy,
)
from app.tools.search import FakeSearch, SerpAPISearch, TavilySearch


def test_url_policy_deny_allow_and_scheme():
    policy = UrlPolicy(allowlist=[], denylist=["adnetwork.example", "*.internal", "localhost"])
    policy.check("https://energy-review.example/page")
    for bad in (
        "https://tracker.adnetwork.example/x",
        "http://db.internal/",
        "http://localhost:8000",
        "ftp://energy-review.example/file",
        "https:///nohost",
    ):
        with pytest.raises(ToolBlockedError):
            policy.check(bad)
    strict = UrlPolicy(allowlist=["energy-review.example"])
    assert strict.is_allowed("https://www.energy-review.example/a")
    assert not strict.is_allowed("https://other.example/a")


async def test_sandbox_retries_transient_then_succeeds():
    attempts = {"n": 0}
    retries: list[int] = []

    async def flaky() -> str:
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise TransientToolError("503")
        return "ok"

    async def on_retry(attempt: int, delay: float, exc: Exception) -> None:
        retries.append(attempt)

    sandbox = ToolSandbox(timeout_seconds=1, max_retries=3, backoff_base=0.001, backoff_max=0.01)
    assert await sandbox.run(flaky, on_retry=on_retry) == "ok"
    assert retries == [1, 2]


async def test_sandbox_gives_up_and_times_out():
    async def slow() -> None:
        await asyncio.sleep(1)

    sandbox = ToolSandbox(timeout_seconds=0.01, max_retries=1, backoff_base=0.001)
    with pytest.raises(TransientToolError, match="2 attempts"):
        await sandbox.run(slow)


async def test_sandbox_does_not_retry_permanent_errors():
    calls = {"n": 0}

    async def missing() -> None:
        calls["n"] += 1
        raise PermanentToolError("404")

    with pytest.raises(PermanentToolError):
        await ToolSandbox(max_retries=5).run(missing)
    assert calls["n"] == 1


def test_backoff_is_exponential_and_capped():
    sandbox = ToolSandbox(backoff_base=0.5, backoff_max=4, jitter=False)
    assert [sandbox.backoff_delay(i) for i in range(5)] == [0.5, 1.0, 2.0, 4.0, 4.0]


async def test_fake_search_ranks_relevant_pages():
    results = await FakeSearch().search("solid-state battery dendrites", max_results=3)
    assert results[0].url.endswith("solid-electrolyte-dendrites-study")
    assert len(results) == 3
    assert await FakeSearch().search("zzzz qqqq") == []


async def test_fake_fetcher_extracts_main_content_and_simulates_flakiness():
    fetcher = FakeFetcher()
    page = await fetcher.fetch("https://energy-review.example/solid-state-batteries-explained")
    assert "solid electrolyte" in page.content
    assert "Cookie settings" not in page.content and "Advertisement" not in page.content
    flaky_url = next(p.url for p in load_corpus() if p.flaky)
    with pytest.raises(TransientToolError):
        await fetcher.fetch(flaky_url)
    assert (await fetcher.fetch(flaky_url)).content
    with pytest.raises(PermanentToolError):
        await fetcher.fetch("https://missing.example/")


def test_extract_main_text_returns_title():
    title, text = extract_main_text(
        "<html><head><title> Hello </title></head><body><article>"
        "<p>" + "Real content sentence. " * 20 + "</p></article></body></html>"
    )
    assert title == "Hello"
    assert "Real content" in text


async def test_tavily_and_serpapi_providers():
    def tavily(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer tv-key"
        assert json.loads(request.content)["query"] == "batteries"
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "url": "https://a.example",
                        "title": "A",
                        "content": "about batteries",
                        "score": 0.9,
                    }
                ]
            },
        )

    results = await TavilySearch("tv-key", transport=httpx.MockTransport(tavily)).search(
        "batteries"
    )
    assert results[0].url == "https://a.example" and results[0].score == 0.9

    def serp(request: httpx.Request) -> httpx.Response:
        assert request.url.params["api_key"] == "sp-key"
        return httpx.Response(
            200,
            json={
                "organic_results": [
                    {"link": "https://b.example", "title": "B", "snippet": "s"},
                    {"link": "https://c.example", "title": "C", "snippet": "t"},
                ]
            },
        )

    results = await SerpAPISearch("sp-key", transport=httpx.MockTransport(serp)).search("q", 1)
    assert [r.url for r in results] == ["https://b.example"]

    rate_limited = TavilySearch("k", transport=httpx.MockTransport(lambda r: httpx.Response(429)))
    with pytest.raises(TransientToolError):
        await rate_limited.search("q")
    bad = SerpAPISearch(
        "k", transport=httpx.MockTransport(lambda r: httpx.Response(401, text="no"))
    )
    with pytest.raises(PermanentToolError):
        await bad.search("q")


async def test_http_fetcher_status_and_content_handling():
    html = (
        "<html><head><title>T</title></head><body><article>"
        + "<p>Main body text here.</p>" * 30
        + "</article></body></html>"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/ok":
            return httpx.Response(200, text=html, headers={"content-type": "text/html"})
        if path == "/busy":
            return httpx.Response(503)
        if path == "/pdf":
            return httpx.Response(200, content=b"%PDF", headers={"content-type": "application/pdf"})
        return httpx.Response(404)

    fetcher = HttpFetcher(transport=httpx.MockTransport(handler))
    page = await fetcher.fetch("https://site.example/ok")
    assert page.title == "T" and "Main body text" in page.content
    with pytest.raises(TransientToolError):
        await fetcher.fetch("https://site.example/busy")
    with pytest.raises(PermanentToolError):
        await fetcher.fetch("https://site.example/pdf")
    with pytest.raises(PermanentToolError):
        await fetcher.fetch("https://site.example/missing")
