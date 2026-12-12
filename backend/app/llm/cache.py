"""Response cache keyed by (provider, model, prompt_hash) so demo runs never hit rate limits (SPEC §4.2)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from app.config import REPO_ROOT

DEFAULT_CACHE_DIR = REPO_ROOT / ".llm_cache"  # git-ignored


def prompt_hash(system: str, prompt: str, images: list[bytes] | None, schema_name: str) -> str:
    h = hashlib.sha256()
    for part in (system, prompt, schema_name):
        h.update(part.encode("utf-8"))
        h.update(b"\x00")
    for img in images or []:
        h.update(hashlib.sha256(img).digest())
    return h.hexdigest()


class ResponseCache:
    """One JSON file per entry. Best effort: a broken cache never breaks a request."""

    def __init__(self, directory: Path | str | None = None):
        self.dir = Path(directory) if directory else DEFAULT_CACHE_DIR

    def _path(self, provider: str, model: str, phash: str) -> Path:
        key = hashlib.sha256(f"{provider}\x00{model}\x00{phash}".encode()).hexdigest()
        return self.dir / f"{key}.json"

    def get(self, provider: str, model: str, phash: str) -> Any | None:
        try:
            return json.loads(self._path(provider, model, phash).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def set(self, provider: str, model: str, phash: str, value: Any) -> None:
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            self._path(provider, model, phash).write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
