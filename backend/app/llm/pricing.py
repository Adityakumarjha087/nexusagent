"""USD pricing per 1M tokens (input, output). Unknown models fall back to provider default."""

from __future__ import annotations

PRICING: dict[str, tuple[float, float]] = {
    # Anthropic
    "claude-opus-5-5": (4.00, 20.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
    # OpenAI
    "gpt-4o": (2.50, 10.00),
    "gpt-4o-mini": (0.15, 0.60),
    # Google
    "gemini-2.5-flash": (0.30, 2.50),
    "gemini-2.5-pro": (1.25, 10.00),
    # Offline fake model: simulated price so cost dashboards show realistic magnitudes.
    "nexus-fake-1": (1.00, 4.00),
}

PROVIDER_DEFAULT: dict[str, tuple[float, float]] = {
    "anthropic": (4.00, 20.00),
    "openai": (2.50, 10.00),
    "gemini": (0.30, 2.50),
    "ollama": (0.0, 0.0),
    "fake": (1.00, 4.00),
}


def cost_usd(provider: str, model: str, input_tokens: int, output_tokens: int) -> float:
    price_in, price_out = PRICING.get(model, PROVIDER_DEFAULT.get(provider, (0.0, 0.0)))
    return round((input_tokens * price_in + output_tokens * price_out) / 1_000_000, 8)
