"""Process-wide singletons: settings, rate repository, store, clock."""

from __future__ import annotations

from datetime import date
from functools import lru_cache

from app.config import get_settings
from app.explain import ExplainLLMClient
from app.rates import CsvRateRepository
from app.retrieval import Retriever, get_default_retriever

from .store import Store

_store = Store()


@lru_cache
def get_rates() -> CsvRateRepository:
    return CsvRateRepository(get_settings().rates_dir)


def get_store() -> Store:
    return _store


def get_retriever() -> Retriever:
    return get_default_retriever()


def get_llm_client() -> ExplainLLMClient | None:
    return None


def today() -> date:
    return date.today()
