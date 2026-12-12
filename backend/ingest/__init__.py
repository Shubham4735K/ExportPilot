"""Offline ingestion: data/corpus_ocr PDFs -> data/processed/chunks.jsonl (PLAN V1).

Modules:
  text.py   pure line-level helpers (token estimate, script filter, page furniture, column gutter, rate rows)
  pdf.py    pdfplumber page extraction (the only module that opens PDFs)
  chunk.py  manifest join, section segmentation, packing, rate-table summaries, JSONL writer, CLI

Run:  python scripts/chunk_corpus.py            (writes data/processed/chunks.jsonl)
      python scripts/chunk_corpus.py --check    (exit 1 if the committed file is stale)
"""
