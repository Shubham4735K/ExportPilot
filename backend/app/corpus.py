"""The corpus file list (data/manifest.csv). Provenance may only point at these files (CLAUDE.md rules 2 and 4)."""

from __future__ import annotations

import csv
from functools import lru_cache
from pathlib import Path


class NotACorpusFile(ValueError):
    pass


@lru_cache
def corpus_files(manifest: Path) -> frozenset[str]:
    """Paths relative to data/corpus, as written in the manifest's `file` column."""
    if not manifest.exists():
        raise NotACorpusFile(f"missing corpus manifest {manifest}")
    with manifest.open(encoding="utf-8", newline="") as fh:
        files = frozenset((r.get("file") or "").strip() for r in csv.DictReader(fh)) - {""}
    if not files:
        raise NotACorpusFile(f"corpus manifest {manifest} lists no files")
    return files


def require_corpus_source(source: str, manifest: Path, what: str) -> None:
    if source not in corpus_files(manifest):
        raise NotACorpusFile(f"{what}: source {source!r} is not a corpus file listed in {manifest.name}")
