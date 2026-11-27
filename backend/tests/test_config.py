from __future__ import annotations

import pytest

from app.core.config import Settings, normalize_database_url


@pytest.mark.parametrize(
    ("raw", "expected", "ssl"),
    [
        (
            "postgres://u:p@host/db?sslmode=require",
            "postgresql+asyncpg://u:p@host/db",
            True,
        ),
        (
            "postgresql://u:p@host/db?sslmode=require&channel_binding=require",
            "postgresql+asyncpg://u:p@host/db",
            True,
        ),
        ("postgresql+asyncpg://u:p@host:5432/db", "postgresql+asyncpg://u:p@host:5432/db", False),
        ("postgresql://u:p@host/db?sslmode=disable", "postgresql+asyncpg://u:p@host/db", False),
        (
            "postgresql://u:p@host/db?application_name=x",
            "postgresql+asyncpg://u:p@host/db?application_name=x",
            False,
        ),
        ("sqlite+aiosqlite:///./x.db", "sqlite+aiosqlite:///./x.db", False),
    ],
)
def test_normalize_database_url(raw: str, expected: str, ssl: bool) -> None:
    assert normalize_database_url(raw) == (expected, ssl)


def test_settings_hosted_postgres_ssl() -> None:
    s = Settings(database_url="postgresql://u:p@host/db?sslmode=require")
    assert s.database_url == "postgresql+asyncpg://u:p@host/db"
    assert s.db_connect_args == {"ssl": "require"}
    assert s.psycopg_conninfo == "postgresql://u:p@host/db?sslmode=require"


def test_settings_local_postgres_no_ssl() -> None:
    s = Settings(database_url="postgresql+asyncpg://nexus:nexus@postgres:5432/nexusagent")
    assert s.db_connect_args == {}
    assert s.psycopg_conninfo == "postgresql://nexus:nexus@postgres:5432/nexusagent"


def test_sqlite_has_no_connect_args() -> None:
    s = Settings(database_url="sqlite+aiosqlite:///./x.db", database_ssl=True)
    assert s.db_connect_args == {}
