"""Tracing: Langfuse (via its public ingestion API) or no-op.

We talk to `/api/public/ingestion` directly with httpx instead of the Langfuse SDK so the
tracer is small, async, batch-oriented and trivially mockable in tests.
"""

from __future__ import annotations

import base64
import uuid
from abc import ABC, abstractmethod
from datetime import UTC, datetime
from typing import Any

import httpx

from app.core.logging import get_logger

log = get_logger(__name__)


def _now() -> str:
    return datetime.now(UTC).isoformat()


class Tracer(ABC):
    @abstractmethod
    def trace(
        self,
        trace_id: str,
        name: str,
        *,
        input: Any = None,
        metadata: dict[str, Any] | None = None,
        user_id: str | None = None,
    ) -> None: ...

    @abstractmethod
    def span(
        self,
        trace_id: str,
        name: str,
        *,
        start: str,
        end: str,
        input: Any = None,
        output: Any = None,
        level: str = "DEFAULT",
        metadata: dict[str, Any] | None = None,
    ) -> str: ...

    @abstractmethod
    def generation(
        self,
        trace_id: str,
        name: str,
        *,
        model: str,
        start: str,
        end: str,
        input: Any,
        output: Any,
        input_tokens: int,
        output_tokens: int,
        cost_usd: float,
    ) -> str: ...

    @abstractmethod
    def update_trace(
        self, trace_id: str, *, output: Any = None, metadata: dict[str, Any] | None = None
    ) -> None: ...

    async def flush(self) -> None:  # pragma: no cover - default no-op
        return None

    def trace_url(self, trace_id: str) -> str | None:
        return None


class NoopTracer(Tracer):
    def trace(self, trace_id: str, name: str, **_: Any) -> None:
        return None

    def span(self, trace_id: str, name: str, **_: Any) -> str:
        return uuid.uuid4().hex

    def generation(self, trace_id: str, name: str, **_: Any) -> str:
        return uuid.uuid4().hex

    def update_trace(self, trace_id: str, **_: Any) -> None:
        return None


class LangfuseTracer(Tracer):
    def __init__(
        self,
        host: str,
        public_key: str,
        secret_key: str,
        *,
        public_url: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        flush_at: int = 25,
    ) -> None:
        token = base64.b64encode(f"{public_key}:{secret_key}".encode()).decode()
        self._http = httpx.AsyncClient(
            base_url=host.rstrip("/"),
            headers={"Authorization": f"Basic {token}"},
            timeout=10,
            transport=transport,
        )
        self.public_url = (public_url or host).rstrip("/")
        self.flush_at = flush_at
        self._buffer: list[dict[str, Any]] = []

    def _push(self, type_: str, body: dict[str, Any]) -> None:
        self._buffer.append(
            {"id": uuid.uuid4().hex, "timestamp": _now(), "type": type_, "body": body}
        )

    def trace(
        self,
        trace_id: str,
        name: str,
        *,
        input: Any = None,
        metadata: dict[str, Any] | None = None,
        user_id: str | None = None,
    ) -> None:
        self._push(
            "trace-create",
            {
                "id": trace_id,
                "name": name,
                "input": input,
                "metadata": metadata or {},
                "userId": user_id,
                "timestamp": _now(),
            },
        )

    def update_trace(
        self, trace_id: str, *, output: Any = None, metadata: dict[str, Any] | None = None
    ) -> None:
        self._push("trace-create", {"id": trace_id, "output": output, "metadata": metadata or {}})

    def span(
        self,
        trace_id: str,
        name: str,
        *,
        start: str,
        end: str,
        input: Any = None,
        output: Any = None,
        level: str = "DEFAULT",
        metadata: dict[str, Any] | None = None,
    ) -> str:
        span_id = uuid.uuid4().hex
        self._push(
            "span-create",
            {
                "id": span_id,
                "traceId": trace_id,
                "name": name,
                "startTime": start,
                "endTime": end,
                "input": input,
                "output": output,
                "level": level,
                "metadata": metadata or {},
            },
        )
        return span_id

    def generation(
        self,
        trace_id: str,
        name: str,
        *,
        model: str,
        start: str,
        end: str,
        input: Any,
        output: Any,
        input_tokens: int,
        output_tokens: int,
        cost_usd: float,
    ) -> str:
        gen_id = uuid.uuid4().hex
        self._push(
            "generation-create",
            {
                "id": gen_id,
                "traceId": trace_id,
                "name": name,
                "model": model,
                "startTime": start,
                "endTime": end,
                "input": input,
                "output": output,
                "usage": {
                    "input": input_tokens,
                    "output": output_tokens,
                    "unit": "TOKENS",
                    "totalCost": cost_usd,
                },
            },
        )
        return gen_id

    @property
    def pending(self) -> int:
        return len(self._buffer)

    async def flush(self) -> None:
        if not self._buffer:
            return
        batch, self._buffer = self._buffer, []
        try:
            resp = await self._http.post("/api/public/ingestion", json={"batch": batch})
            if resp.status_code >= 400:
                log.warning(
                    "langfuse_ingestion_failed", status=resp.status_code, body=resp.text[:200]
                )
        except httpx.HTTPError as exc:
            log.warning("langfuse_unreachable", error=str(exc))

    async def maybe_flush(self) -> None:
        if len(self._buffer) >= self.flush_at:
            await self.flush()

    def trace_url(self, trace_id: str) -> str | None:
        return f"{self.public_url}/trace/{trace_id}"


def now_iso() -> str:
    return _now()
