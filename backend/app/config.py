"""Runtime settings, read from the environment (documented in .env.example)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

# CLAUDE.md rule 6: no amounts for shipping bills dated after this day.
VALIDITY_HORIZON = date(2026, 12, 31)


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    llm_provider: str
    database_url: str | None

    @property
    def rates_dir(self) -> Path:
        return self.data_dir / "rates"

    @property
    def rules_file(self) -> Path:
        return self.data_dir / "rules" / "rules_candidates.json"

    @property
    def testset_dir(self) -> Path:
        return self.data_dir / "testset"

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"


@lru_cache
def get_settings() -> Settings:
    data_dir = os.environ.get("EXPORTPILOT_DATA_DIR") or str(REPO_ROOT / "data")
    return Settings(
        data_dir=Path(data_dir),
        llm_provider=os.environ.get("LLM_PROVIDER", "fake"),
        database_url=os.environ.get("DATABASE_URL") or None,
    )
