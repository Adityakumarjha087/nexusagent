"""Tool sandboxing: URL allow/deny policy, per-call timeouts, retries with exponential backoff."""

from __future__ import annotations

import asyncio
import fnmatch
import random
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import TypeVar
from urllib.parse import urlparse

import httpx

T = TypeVar("T")


class ToolError(Exception):
    """Base class for tool failures."""


class TransientToolError(ToolError):
    """Retryable failure (timeouts, 5xx, 429, connection resets)."""


class PermanentToolError(ToolError):
    """Non-retryable failure (404, invalid input, parse failure)."""


class ToolBlockedError(PermanentToolError):
    """The URL policy rejected the request."""


def _host_matches(host: str, pattern: str) -> bool:
    pattern = pattern.lower().strip()
    if any(ch in pattern for ch in "*?["):
        return fnmatch.fnmatch(host, pattern)
    return host == pattern or host.endswith("." + pattern)


@dataclass(slots=True)
class UrlPolicy:
    allowlist: list[str] = field(default_factory=list)
    denylist: list[str] = field(default_factory=list)

    def check(self, url: str) -> None:
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"}:
            raise ToolBlockedError(f"Scheme '{parsed.scheme}' is not allowed")
        host = (parsed.hostname or "").lower()
        if not host:
            raise ToolBlockedError("URL has no host")
        if any(_host_matches(host, p) for p in self.denylist):
            raise ToolBlockedError(f"Host '{host}' is on the deny list")
        if self.allowlist and not any(_host_matches(host, p) for p in self.allowlist):
            raise ToolBlockedError(f"Host '{host}' is not on the allow list")

    def is_allowed(self, url: str) -> bool:
        try:
            self.check(url)
        except ToolBlockedError:
            return False
        return True


RetryHook = Callable[[int, float, Exception], Awaitable[None]]


@dataclass(slots=True)
class ToolSandbox:
    timeout_seconds: float = 15.0
    max_retries: int = 3
    backoff_base: float = 0.5
    backoff_max: float = 8.0
    jitter: bool = True

    def backoff_delay(self, attempt: int) -> float:
        delay: float = min(self.backoff_max, self.backoff_base * (2**attempt))
        if self.jitter:
            delay *= random.uniform(0.5, 1.0)  # noqa: S311 - jitter, not crypto
        return delay

    async def run(
        self, fn: Callable[[], Awaitable[T]], *, on_retry: RetryHook | None = None
    ) -> T:
        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                return await asyncio.wait_for(fn(), timeout=self.timeout_seconds)
            except PermanentToolError:
                raise
            except (TimeoutError, TransientToolError, httpx.TransportError) as exc:
                last_exc = (
                    TransientToolError(f"Timed out after {self.timeout_seconds}s")
                    if isinstance(exc, TimeoutError)
                    else exc
                )
                if attempt >= self.max_retries:
                    break
                delay = self.backoff_delay(attempt)
                if on_retry is not None:
                    await on_retry(attempt + 1, delay, last_exc)
                await asyncio.sleep(delay)
        raise TransientToolError(
            f"Failed after {self.max_retries + 1} attempts: {last_exc}"
        ) from last_exc
