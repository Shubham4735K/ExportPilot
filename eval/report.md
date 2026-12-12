# ExportPilot — AI/RAG & Evaluation Report (V6)

Generated: 2026-12-12 11:54 UTC
Embedder: `hashed-ngram-384-fallback` (384-d)

## Summary Metrics

| Component | Metric | Measured Value | Target / Status |
|---|---|---|---|
| V1 Chunking | Total chunks | 1153 ({'prose': 728, 'rate_table_summary': 355, 'table': 70}) | Deterministic |
| V1 Chunking | Chunks > 500 tokens | 0 | 0 |
| V1 Chunking | Rate leaks in summary chunks | 0 | 0 |
| V1 Chunking | OCR review flagged docs | 3 | Flagged without fabrication |
| V2/V3 Retrieval | Hit@5 | 0.875 | >= 0.850 |
| V2/V3 Retrieval | Recall@5 | 0.875 | — |
| V2/V3 Retrieval | Precision@5 | 0.275 | — |
| V2/V3 Retrieval | MRR | 0.779 | — |
| V4 Citations | Verified rule & validity citations | 26/26 (23 exact, 3 OCR-exception) | 100% |
| V4 Citations | Invalid/fake citation rejection | PASS | PASS |
| V5 Explainability | Numeric & citation groundedness | 1.000 (12 cases) | 1.000 |
| V5 Explainability | Citation correctness | 1.000 | 1.000 |
| V5 Explainability | Key-fact coverage | 0.958 | >= 0.850 |
| Golden Engine (Shubham) | Finding recall / precision | 1.000 / 1.000 | 1.000 / 1.000 |
| Golden Engine (Shubham) | Exact Decimal amount match | 13/13 | 13/13 |
| Extraction (Harsh H4/H5) | Field accuracy | N/A (pending on branch) | Teammate dependency |

## V1 OCR Review Flagged Documents

- `RoDTEP/41_Notification_2026_27.pdf`
- `RoDTEP/Notification No. 39 (English).pdf`
- `RoDTEP/Notification+No.15+dt.+30.04.2026.pdf`

## V3 Retrieval Breakdown by Scheme

| Scheme | Cases | Hit@5 | Recall@5 | Precision@5 | MRR |
|---|---|---|---|---|---|
| Drawback | 7 | 0.714 | 0.714 | 0.200 | 0.714 |
| FTP | 2 | 1.000 | 1.000 | 0.400 | 0.750 |
| RoDTEP | 9 | 0.889 | 0.889 | 0.311 | 0.689 |
| RoSCTL | 6 | 1.000 | 1.000 | 0.267 | 1.000 |

## Retrieval Misses

- `Q08`: Which HS chapters are covered under Appendix 4R RoDTEP schedule for Chapter 84 machinery? (got: RoDTEP/Appendix+4R+wef+10th+October+2024.pdf#p82, RoDTEP/Appendix+4R+wef+10th+October+2024.pdf#p155, RoDTEP/Appendix+4R+wef+10th+October+2024.pdf#p84, RoDTEP/Appendix+4R+wef+10th+October+2024.pdf#p148, RoDTEP/Appendix+4R+wef+10th+October+2024.pdf#p251)
- `Q15`: Does All Industry Rate of Duty Drawback apply to exports against Advance Authorisation, DFIA, 100% EOU or SEZ? (got: Foreign Trade Policy/HBP_2023.pdf#p160, Foreign Trade Policy/Foreign Trade Policy 2023.pdf#p46, Foreign Trade Policy/FTP2023_Chapter04.pdf#p4, Foreign Trade Policy/HBP_2023.pdf#p83, Foreign Trade Policy/HBP_2023.pdf#p205)
- `Q20`: What changes did Notification 33/2024-Customs amend in the Duty Drawback schedule for Chapters 42 and 63? (got: Duty Drawback/csnt33-2024.pdf#p7, Duty Drawback/csnt33-2024.pdf#p7, Duty Drawback/csnt33-2024.pdf#p6, Duty Drawback/csnt33-2024.pdf#p7, Duty Drawback/csnt33-2024.pdf#p5)

## Citation Failures

- None

## V5 Explainability Per-Case Results

| Case | Expect Grounded | Grounded OK | Citations OK | Key-Fact Coverage | Citations |
|---|---|---|---|---|---|
| T1 | True | True | True | 1.00 | 3 |
| T2 | True | True | True | 1.00 | 3 |
| T3 | True | True | True | 1.00 | 3 |
| T4 | True | True | True | 1.00 | 3 |
| T5 | True | True | True | 1.00 | 3 |
| E1 | True | True | True | 1.00 | 3 |
| E2 | True | True | True | 0.50 | 3 |
| E3 | True | True | True | 1.00 | 3 |
| E5 | True | True | True | 1.00 | 3 |
| X1 | True | True | True | 1.00 | 3 |
| X2 | True | True | True | 1.00 | 3 |
| OOS | False | True | True | 1.00 | 0 |

## Known Limitations & Teammate Dependencies

- **Embedding model:** `BAAI/bge-small-en-v1.5` requires `sentence-transformers` / `fastembed` and cached model weights; in this offline Python 3.14 environment, `InMemoryHybridRetriever` automatically uses `hashed-ngram-384-fallback` (384-d) behind the same `Embedder` protocol.
- **Vector database:** Docker / PostgreSQL + pgvector is not running on this machine; `PgVectorHybridRetriever` and `backend/ingest/load_chunks.py` implement the `001_init.sql` SQL path while `InMemoryHybridRetriever` runs locally.
- **LLM provider (Harsh H1) & `/ask` wiring (Shubham B9):** `backend/app/llm/` is unpopulated and `POST /api/v1/ask` returns `501` until B9 wires `search` + `explain`. Evaluation uses the deterministic grounded template path; LLM post-check retry/fallback is covered in `tests/unit/explain/test_postcheck.py`.
- **Document extraction (Harsh H4/H5):** Extraction accuracy is omitted (not fabricated) because H4/H5 is not yet implemented on this branch.
- **Corpus OCR quality:** `RoDTEP/41_Notification_2026_27.pdf`, `RoDTEP/Notification No. 39 (English).pdf`, and `RoDTEP/Notification+No.15+dt.+30.04.2026.pdf` have OCR artifacts and are flagged `ocr_review_required=True`.
