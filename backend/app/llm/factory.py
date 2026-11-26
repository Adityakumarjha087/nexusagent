"""Build the configured LLM provider from settings."""

from __future__ import annotations

from app.core.config import Settings
from app.llm.base import LLMError, LLMProvider


def build_llm(settings: Settings) -> LLMProvider:
    provider = settings.llm_provider
    if provider == "fake":
        from app.llm.fake import FakeLLM

        return FakeLLM(
            model=settings.llm_model or "nexus-fake-1", latency_ms=settings.fake_llm_latency_ms
        )
    if provider == "anthropic":
        from app.llm.anthropic_provider import AnthropicProvider

        if not settings.anthropic_api_key:
            raise LLMError("ANTHROPIC_API_KEY is required for LLM_PROVIDER=anthropic")
        return AnthropicProvider(
            settings.anthropic_api_key, settings.llm_model, timeout=settings.llm_timeout_seconds
        )
    if provider == "openai":
        from app.llm.openai_provider import OpenAIProvider

        if not settings.openai_api_key:
            raise LLMError("OPENAI_API_KEY is required for LLM_PROVIDER=openai")
        return OpenAIProvider(
            settings.openai_api_key,
            settings.llm_model,
            base_url=settings.openai_base_url,
            timeout=settings.llm_timeout_seconds,
        )
    if provider == "gemini":
        from app.llm.rest_providers import GeminiProvider

        return GeminiProvider(settings.gemini_api_key, settings.llm_model)
    if provider == "ollama":
        from app.llm.rest_providers import OllamaProvider

        return OllamaProvider(settings.ollama_base_url, settings.llm_model)
    raise LLMError(f"Unknown LLM provider: {provider}")  # pragma: no cover
