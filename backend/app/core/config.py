"""Application settings loaded from environment variables (12-factor)."""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

LLMProviderName = Literal["fake", "anthropic", "openai", "gemini", "ollama"]
SearchProviderName = Literal["fake", "tavily", "serpapi"]
FetchProviderName = Literal["fake", "http"]
ExecutorName = Literal["inline", "arq"]
DEV_JWT_SECRET = "change-me-in-production-please-32b"  # noqa: S105 - dev default only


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
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def langfuse_enabled(self) -> bool:
        return bool(self.langfuse_host and self.langfuse_public_key and self.langfuse_secret_key)


@lru_cache
def get_settings() -> Settings:
    return Settings()
