"""Process-wide singletons: settings, rate repository, store, clock."""

from __future__ import annotations

import logging
from datetime import date
from functools import lru_cache

from app.config import get_settings
from app.explain import SYSTEM_PROMPT, ExplainLLMClient
from app.llm import LLMClient, LLMError, ProviderChain, ProviderError, build_client
from app.rates import CsvRateRepository
from app.retrieval import Retriever, get_default_retriever

from .store import Store

logger = logging.getLogger(__name__)
_store = Store()


class _ChainExplainAdapter:
    """Adapt Harsh's ProviderChain (H1) to Shivam's ExplainLLMClient protocol (V5)."""

    def __init__(self, chain: ProviderChain) -> None:
        self._chain = chain

    def generate_explanation(self, prompt: str) -> str:
        errors: list[str] = []
        for provider in self._chain.providers:
            try:
                # Explanations are prose with [c:<id>] citations, so the provider must not force JSON output.
                return provider.generate(system=SYSTEM_PROMPT, prompt=prompt, json_mode=False)
            except ProviderError as exc:
                errors.append(str(exc))
        raise LLMError("; ".join(errors) or "no LLM provider available")


@lru_cache
def get_rates() -> CsvRateRepository:
    return CsvRateRepository(get_settings().rates_dir)


def get_store() -> Store:
    return _store


def get_retriever() -> Retriever:
    return get_default_retriever()


def get_extraction_client() -> LLMClient:
    return build_client()


def get_llm_client() -> ExplainLLMClient | None:
    if get_settings().llm_provider.lower() == "fake":
        return None
    try:
        return _ChainExplainAdapter(build_client())
    except LLMError as exc:
        logger.warning("LLM explanation unavailable (%s); falling back to template.", exc)
        return None


def today() -> date:
    return date.today()
