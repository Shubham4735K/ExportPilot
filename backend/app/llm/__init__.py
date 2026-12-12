"""LLM adapter: provider-agnostic client with failover, response cache and validated JSON output."""

from __future__ import annotations

import os

import httpx

from app.config import Settings, get_settings

from .base import (
    AllProvidersFailed,
    ExtractionResult,
    LLMClient,
    LLMError,
    LLMValidationError,
    Provider,
    ProviderError,
)
from .cache import ResponseCache
from .client import ProviderChain, parse_json
from .fake import FakeProvider
from .gemini import GeminiProvider
from .groq import GroqProvider

# Model names are configuration, not code: override with GEMINI_MODEL / GROQ_MODEL. Verify against the
# provider's current model list and free-tier quota before the demo.
DEFAULT_MODELS = {"gemini": "gemini-flash-latest", "groq": "llama-3.3-70b-versatile"}


def _make(name: str, env: os._Environ | dict, client: httpx.Client | None) -> Provider | None:
    if name == "gemini":
        key = env.get("GEMINI_API_KEY") or env.get("GOOGLE_API_KEY")
        return GeminiProvider(key, env.get("GEMINI_MODEL") or DEFAULT_MODELS["gemini"], client=client) if key else None
    if name == "groq":
        key = env.get("GROQ_API_KEY")
        return GroqProvider(key, env.get("GROQ_MODEL") or DEFAULT_MODELS["groq"], client=client) if key else None
    return None


def build_client(
    settings: Settings | None = None,
    *,
    env: dict | None = None,
    cache: ResponseCache | None = None,
    http_client: httpx.Client | None = None,
) -> ProviderChain:
    """Primary = LLM_PROVIDER; any other provider with a key configured becomes a fallback.
    `fake` (the default, and forced in tests) never uses the network."""
    settings = settings or get_settings()
    env = env if env is not None else os.environ
    primary = settings.llm_provider.lower()
    if primary == "fake":
        return ProviderChain([FakeProvider()], cache=None)
    order = [primary] + [n for n in ("gemini", "groq") if n != primary]
    providers = [p for n in order if (p := _make(n, env, http_client))]
    if not providers or providers[0].name != primary:
        raise LLMError(f"LLM_PROVIDER={primary} but its API key is not set (see .env.example)")
    return ProviderChain(providers, cache=cache or ResponseCache())


__all__ = [
    "AllProvidersFailed",
    "ExtractionResult",
    "FakeProvider",
    "GeminiProvider",
    "GroqProvider",
    "LLMClient",
    "LLMError",
    "LLMValidationError",
    "Provider",
    "ProviderChain",
    "ProviderError",
    "ResponseCache",
    "build_client",
    "parse_json",
]
