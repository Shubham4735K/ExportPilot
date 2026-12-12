"""Chunk the OCR'd corpus for retrieval (PLAN V1): data/corpus_ocr + data/manifest.csv -> data/processed/chunks.jsonl.

Usage:  python scripts/chunk_corpus.py            rebuild data/processed/chunks.jsonl
        python scripts/chunk_corpus.py --check    exit 1 if the committed file is stale
Needs data/corpus_ocr (python scripts/ocr_corpus.py) and pdfplumber.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from ingest.chunk import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
