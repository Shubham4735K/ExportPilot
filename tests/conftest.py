"""Shared pytest setup for ExportPilot.

- Makes `backend/` importable as the root for `app.*` imports.
- Forces the fake LLM provider and blocks real API keys, so tests are deterministic and offline.
- Provides paths to the corpus (read-only), rate CSVs and the golden test set.
"""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "golden: end-to-end checks against data/testset expected outputs")
    config.addinivalue_line("markers", "db: needs a running Postgres (docker compose up -d db)")
    config.addinivalue_line("markers", "llm: calls a real LLM provider; never runs by default")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    skip_llm = pytest.mark.skip(reason="real LLM calls are disabled in tests")
    for item in items:
        if "llm" in item.keywords:
            item.add_marker(skip_llm)


@pytest.fixture(autouse=True)
def _offline_llm(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rules decide, the LLM only extracts/explains: tests never depend on a live model."""
    monkeypatch.setenv("LLM_PROVIDER", "fake")
    for key in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(key, raising=False)


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return ROOT


@pytest.fixture(scope="session")
def corpus_dir() -> Path:
    """Source PDFs. Read-only: tests must never write here."""
    return ROOT / "data" / "corpus"


@pytest.fixture(scope="session")
def rates_dir() -> Path:
    return ROOT / "data" / "rates"


@pytest.fixture(scope="session")
def testset_dir() -> Path:
    return ROOT / "data" / "testset"
