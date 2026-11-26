from __future__ import annotations

import os
import tempfile
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

_TMP = Path(tempfile.mkdtemp(prefix="nexusagent-tests-"))
os.environ.update(
    {
        "DATABASE_URL": f"sqlite+aiosqlite:///{_TMP / 'test.db'}",
        "ENVIRONMENT": "test",
        "LOG_JSON": "false",
        "LOG_LEVEL": "WARNING",
        "RATE_LIMIT_ENABLED": "false",
        "TOOL_BACKOFF_BASE_SECONDS": "0.001",
        "TOOL_BACKOFF_MAX_SECONDS": "0.01",
        "EXECUTOR": "inline",
        "LLM_PROVIDER": "fake",
        "SEARCH_PROVIDER": "fake",
        "FETCH_PROVIDER": "fake",
        "JWT_SECRET": "test-secret-key-for-unit-tests-only-32b",
    }
)
for key in ("REDIS_URL", "LANGFUSE_HOST", "ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
    os.environ.pop(key, None)

import httpx  # noqa: E402
import pytest  # noqa: E402
from asgi_lifespan import LifespanManager  # noqa: E402
from sqlmodel import SQLModel  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.db import models  # noqa: E402, F401
from app.db.session import get_engine  # noqa: E402
from app.main import create_app  # noqa: E402
from app.services.container import Container, build_container, set_container  # noqa: E402
from app.services.executor import InlineExecutor  # noqa: E402


@pytest.fixture(autouse=True)
async def _fresh_db() -> AsyncIterator[None]:
    engine = get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.drop_all)
        await conn.run_sync(SQLModel.metadata.create_all)
    yield


@pytest.fixture
async def container() -> AsyncIterator[Container]:
    c = await build_container(get_settings())
    c.executor = InlineExecutor(c)
    set_container(c)
    yield c
    await c.executor.aclose()
    set_container(None)


@pytest.fixture
async def client(container: Container) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app()
    app.state.container_override = container
    async with LifespanManager(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
            yield ac


async def register(
    client: httpx.AsyncClient, email: str = "user@example.com", password: str = "password123"
) -> dict[str, Any]:
    resp = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": password, "full_name": "Test User"},
    )
    assert resp.status_code == 201, resp.text
    data: dict[str, Any] = resp.json()
    return data


def auth(tokens: dict[str, Any]) -> dict[str, str]:
    return {"Authorization": f"Bearer {tokens['access_token']}"}


async def set_role(email: str, role: str) -> None:
    from sqlmodel import select

    from app.db.models import Role, User
    from app.db.session import get_sessionmaker

    async with get_sessionmaker()() as session:
        user = (await session.exec(select(User).where(User.email == email))).one()
        user.role = Role(role)
        session.add(user)
        await session.commit()
