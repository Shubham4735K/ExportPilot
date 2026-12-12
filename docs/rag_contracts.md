# AI/RAG Integration Contracts (V1–V6, Shivam)

This document records the exact interfaces provided by `backend/ingest/`, `backend/app/retrieval/`, and `backend/app/explain/`, and the pending teammate-owned integration points that were intentionally left untouched.

## 1. Provided Python Interfaces

### V1 — Offline Corpus Chunking (`backend/ingest/`)
- CLI: `python scripts/chunk_corpus.py` (writes gitignored `data/processed/chunks.jsonl`)
- Check staleness: `python scripts/chunk_corpus.py --check`
- Key features:
  - Deterministic IDs (`id`, `chunk_key`, `content_sha256`), 1-based `page_from`/`page_to`, `section_path`, `para_refs`, `authority`, `scheme`, `schemes`.
  - Rate tables summarized at `(schedule, HS chapter)` granularity (`chunk_type="rate_table_summary"`); individual rate/cap values are never placed into RAG chunks.
  - Corrupted OCR / mismatched notification headers flagged via `ocr_review_required: bool` and `ocr_warnings: list[str]` without fabricating missing text (notably `RoDTEP/41_Notification_2026_27.pdf`, `RoDTEP/Notification No. 39 (English).pdf`, and `RoDTEP/Notification+No.15+dt.+30.04.2026.pdf`).

### V2 — Embeddings & Hybrid Retrieval (`backend/app/retrieval/search.py`)
```python
from app.retrieval import search, InMemoryHybridRetriever, PgVectorHybridRetriever

chunks = search(query: str, scheme: Scheme | None = None, k: int = 5)
```
- Uses 384-d `BAAI/bge-small-en-v1.5` (with query-only instruction prefix) when `sentence-transformers` or `fastembed` and local weights are available; otherwise falls back cleanly to `HashedNgramEmbedder(dim=384)`.
- Combines vector cosine top-20, FTS `english` top-20, and FTS `simple` top-20 using Reciprocal Rank Fusion (`k=60`).
- Supports metadata filters: `scheme` (matches primary `scheme` or cross-scheme `schemes`), `source_doc`, `authority`, `chunk_type`.
- Postgres loader (`backend/ingest/load_chunks.py`) and `PgVectorHybridRetriever` target `backend/migrations/001_init.sql`.

### V4 — Citation Resolver (`backend/app/retrieval/citations.py`)
```python
from app.retrieval import resolve_citation, CitationResolver

citation = resolve_citation(key: str)  # -> app.models.Citation (chunk_id populated)
```
- Resolves verified keys from `data/rules/rules_candidates.json` and `data/rates/scheme_validity.csv` into `app.models.Citation`.
- `CitationResolver.verify_citation(citation)` detects missing sources, out-of-range pages, mismatched `chunk_id`s, and unverified quotes.

### V5 — Grounded Explainability (`backend/app/explain/`)
```python
from app.explain import explain, Explanation, ExplainLLMClient

result: Explanation = explain(
    question: str,
    facts: EvaluationResult | None,
    chunks: list[Chunk],
    llm_client: ExplainLLMClient | None = None,
)
```
- Enforces `CLAUDE.md` rule 8 via `verify_explanation()`: rejects answers citing unknown `[c:<id>]` IDs or introducing numbers absent from `facts` (or `chunks` when `facts is None`).
- Retries once with a repair prompt, then falls back to deterministic `templated_explanation()`.
- Returns `"I couldn't find sufficient verified evidence..."` with `grounded=False` when retrieval RRF score or term relevance is insufficient.

## 2. Pending Teammate Dependencies (Not Modified)

1. **Shubham — B9 (`POST /api/v1/ask` in `backend/app/api/routes.py`):**
   - Currently returns `501 NOT_IMPLEMENTED`.
   - Required wiring:
     1. If `req.shipment_id` is provided, fetch `EvaluationResult` from `store` (running `evaluate()` if needed).
     2. Call `chunks = search(req.question, scheme=detected_scheme_or_None, k=5)`.
     3. Call `exp = explain(req.question, facts, chunks, llm_client=...)`.
     4. Return `{answer: exp.answer, citations: [c.model_dump() for c in exp.citations], grounded: exp.grounded}` matching SPEC §7.
2. **Harsh — H1 (`backend/app/llm/`):**
   - `backend/app/llm/__init__.py` is currently empty on this branch.
   - To plug `LLMClient` into V5, pass an adapter implementing `ExplainLLMClient.generate_explanation(prompt: str) -> str` to `explain(..., llm_client=adapter)`.
3. **Harsh — H4/H5 (`backend/app/extraction/`, `backend/app/normalise/build.py`):**
   - Extraction accuracy in `scripts/eval.py` / `eval/report.md` is reported as `N/A (pending on branch)` until PDF extraction lands.
