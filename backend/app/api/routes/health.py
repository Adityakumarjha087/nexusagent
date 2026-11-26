from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.core.config import get_settings
from app.db.session import get_engine
from app.services.container import get_container

router = APIRouter(tags=["health"])


@router.get("/health", summary="Liveness probe")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": get_settings().app_name}


@router.get("/health/ready", summary="Readiness probe (database, redis)")
async def ready() -> JSONResponse:
    checks: dict[str, Any] = {}
    try:
        async with get_engine().connect() as conn:
            await conn.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception as exc:
        checks["database"] = f"error: {exc.__class__.__name__}"
    container = get_container()
    if container.redis is not None:
        try:
            await container.redis.ping()
            checks["redis"] = "ok"
        except Exception as exc:
            checks["redis"] = f"error: {exc.__class__.__name__}"
    settings = get_settings()
    checks["providers"] = {
        "llm": settings.llm_provider,
        "search": settings.search_provider,
        "fetch": settings.fetch_provider,
        "executor": settings.executor,
        "tracing": "langfuse" if settings.langfuse_enabled else "disabled",
    }
    healthy = all(v == "ok" for k, v in checks.items() if k in ("database", "redis"))
    return JSONResponse(
        status_code=200 if healthy else 503,
        content={"status": "ok" if healthy else "degraded", "checks": checks},
    )
