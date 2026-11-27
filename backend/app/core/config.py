"""Application settings loaded from environment variables (12-factor)."""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated, Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

LLMProviderName = Literal["fake", "anthropic", "openai", "gemini", "ollama"]
SearchProviderName = Literal["fake", "tavily", "serpapi"]
FetchProviderName = Literal["fake", "http"]
ExecutorName = Literal["inline", "arq"]
DEV_JWT_SECRET = "change-me-in-production-please-32b"  # noqa: S105 - dev default only

# libpq-only query parameters that asyncpg rejects as connect() kwargs.
_LIBPQ_ONLY_PARAMS = {"sslmode", "channel_binding"}
_SSL_REQUIRED_MODES = {"require", "verify-ca", "verify-full"}


def normalize_database_url(url: str) -> tuple[str, bool]:
    """Coerce hosted Postgres URLs (Neon, Render, Heroku style) to the asyncpg driver.

    Returns ``(url, ssl_required)``: ``postgres://`` / ``postgresql://`` become
    ``postgresql+asyncpg://`` and libpq-only params (``sslmode``, ``channel_binding``) are
    stripped because asyncpg rejects them; SSL is then passed explicitly via connect args.
    """
    if url.startswith("postgres://"):
        url = "postgresql+asyncpg://" + url[len("postgres://") :]
    elif url.startswith("postgresql://"):
        url = "postgresql+asyncpg://" + url[len("postgresql://") :]
    if not url.startswith("postgresql+asyncpg://"):
        return url, False
    parts = urlsplit(url)
    params = parse_qsl(parts.query, keep_blank_values=True)
    ssl_required = any(k == "sslmode" and v in _SSL_REQUIRED_MODES for k, v in params)
    kept = [(k, v) for k, v in params if k not in _LIBPQ_ONLY_PARAMS]
    if any(k == "ssl" and v in ("true", "require") for k, v in kept):
        ssl_required = True
        kept = [(k, v) for k, v in kept if k != "ssl"]
    return urlunsplit(parts._replace(query=urlencode(kept))), ssl_required


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "NexusAgent"
    environment: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    log_json: bool = True
    api_prefix: str = "/api/v1"
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:20400"]
    )

    # Persistence
    database_url: str = "sqlite+aiosqlite:///./nexusagent.db"
    database_ssl: bool = False
    db_pool_size: int = Field(default=10, ge=1)
    db_max_overflow: int = Field(default=10, ge=0)
    redis_url: str | None = None

    # Auth
    jwt_secret: str = DEV_JWT_SECRET
    jwt_algorithm: str = "HS256"
    access_token_ttl_minutes: int = 15
    refresh_token_ttl_days: int = 7

    # Rate limiting
    rate_limit_default: str = "120/minute"
    rate_limit_auth: str = "10/minute"
    rate_limit_runs: str = "20/minute"
    rate_limit_enabled: bool = True

    # Execution
    executor: ExecutorName = "inline"

    # LLM
    llm_provider: LLMProviderName = "fake"
    llm_model: str | None = None
    llm_timeout_seconds: float = 120.0
    llm_max_output_tokens: int = 4096
    fake_llm_latency_ms: int = 0
    fake_tool_latency_ms: int = 0
    anthropic_api_key: str | None = None
    openai_api_key: str | None = None
    openai_base_url: str | None = None
    gemini_api_key: str | None = None
    ollama_base_url: str = "http://localhost:11434"

    # Search / fetch tools
    search_provider: SearchProviderName = "fake"
    fetch_provider: FetchProviderName = "fake"
    tavily_api_key: str | None = None
    serpapi_api_key: str | None = None
    tool_timeout_seconds: float = 15.0
    tool_max_retries: int = 3
    tool_backoff_base_seconds: float = 0.5
    tool_backoff_max_seconds: float = 8.0
    url_allowlist: Annotated[list[str], NoDecode] = Field(default_factory=list)
    url_denylist: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: [
            "localhost",
            "127.0.0.1",
            "*.internal",
            "169.254.169.254",
            "adnetwork.example",
        ]
    )
    max_page_chars: int = 20000

    # Reliability
    stale_run_minutes: int = Field(default=15, ge=1)

    # Budgets
    default_token_budget: int = 60000
    max_token_budget: int = 2_000_000

    # Observability (Langfuse)
    langfuse_host: str | None = None
    langfuse_public_key: str | None = None
    langfuse_secret_key: str | None = None
    langfuse_public_url: str | None = None

    @field_validator("cors_origins", "url_allowlist", "url_denylist", mode="before")
    @classmethod
    def _split_csv(cls, value: object) -> object:
        if isinstance(value, str):
            stripped = value.strip()
            if stripped.startswith("["):
                return value
            return [item.strip() for item in stripped.split(",") if item.strip()]
        return value

    @model_validator(mode="after")
    def _normalize_database(self) -> Settings:
        url, ssl_required = normalize_database_url(self.database_url)
        self.database_url = url
        self.database_ssl = self.database_ssl or ssl_required
        return self

    @model_validator(mode="after")
    def _validate_production(self) -> Settings:
        if self.environment == "production":
            if self.jwt_secret == DEV_JWT_SECRET or len(self.jwt_secret) < 32:
                raise ValueError(
                    "JWT_SECRET must be set to a random value of at least 32 characters"
                )
            if "*" in self.cors_origins:
                raise ValueError("CORS_ORIGINS must list explicit origins in production")
        if self.default_token_budget > self.max_token_budget:
            raise ValueError("DEFAULT_TOKEN_BUDGET cannot exceed MAX_TOKEN_BUDGET")
        return self

    def safe_summary(self) -> dict[str, object]:
        """Non-secret configuration snapshot for startup logs."""
        return {
            "environment": self.environment,
            "llm_provider": self.llm_provider,
            "llm_model": self.llm_model or "default",
            "search_provider": self.search_provider,
            "fetch_provider": self.fetch_provider,
            "executor": self.executor,
            "database": self.database_url.split("://", 1)[0],
            "redis": bool(self.redis_url),
            "tracing": "langfuse" if self.langfuse_enabled else "disabled",
            "cors_origins": self.cors_origins,
        }

    @property
    def db_connect_args(self) -> dict[str, object]:
        """Driver connect args for SQLAlchemy/asyncpg (SSL for hosted Postgres)."""
        return {"ssl": "require"} if self.database_ssl and not self.is_sqlite else {}

    @property
    def psycopg_conninfo(self) -> str:
        """libpq-style URL for psycopg (LangGraph checkpointer)."""
        url = self.database_url.replace("postgresql+asyncpg://", "postgresql://")
        if self.database_ssl:
            url += ("&" if "?" in url else "?") + "sslmode=require"
        return url

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def langfuse_enabled(self) -> bool:
        return bool(self.langfuse_host and self.langfuse_public_key and self.langfuse_secret_key)


@lru_cache
def get_settings() -> Settings:
    return Settings()
