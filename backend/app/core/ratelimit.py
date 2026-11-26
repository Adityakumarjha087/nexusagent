"""Rate limiting via slowapi (Redis-backed when REDIS_URL is set, else in-memory)."""

from __future__ import annotations

from fastapi import Request
from fastapi.responses import JSONResponse
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from app.core.config import get_settings


def _key(request: Request) -> str:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer ") and len(auth) > 20:
        return "tok:" + auth[-24:]
    return get_remote_address(request)


_settings = get_settings()
limiter = Limiter(
    key_func=_key,
    default_limits=[_settings.rate_limit_default],
    storage_uri=_settings.redis_url or "memory://",
    enabled=_settings.rate_limit_enabled,
    headers_enabled=False,
)


async def rate_limit_handler(request: Request, exc: Exception) -> JSONResponse:
    detail = exc.detail if isinstance(exc, RateLimitExceeded) else "rate limited"
    return JSONResponse(
        status_code=429,
        content={
            "error": {
                "code": "rate_limited",
                "message": f"Rate limit exceeded: {detail}",
                "details": None,
            }
        },
        headers={"Retry-After": "60"},
    )
