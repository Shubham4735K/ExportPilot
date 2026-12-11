# ExportPilot — export compliance & incentive assistant

Spec: `SPEC.md` is the source of truth for scope, API contract and rule catalogue. Read it before non-trivial changes.

## Commands
- Tests: `pytest -q` (from repo root)
- DB: `docker compose up -d db` (Postgres 16 + pgvector)
- API: `uvicorn app.main:app --reload --app-dir backend` → http://localhost:8000/docs
- UI: `cd frontend && npm install && npm run dev` → http://localhost:3000
- Format: `ruff format <file>` (runs automatically on edit via hook)

## Hard rules
1. **Rules decide; the LLM extracts and explains.** The LLM never decides eligibility, never computes or
   adjusts an amount, never picks a rate. Eligibility and money come only from `backend/app/rules/`.
2. **Nothing from memory.** No rates, caps, HS codes, drawback tariff items or notification numbers
   typed from memory, in code, tests or prompts. They come from `data/rates/*.csv` (extracted from
   `data/corpus/`) or the DB. Test fixtures may use synthetic values, labelled as such.
3. **Money is `Decimal`.** Never `float` for amounts, rates, caps, quantities or FOB. Construct from
   strings (`Decimal("2.5")`). Round half-up to ₹1 only at display.
4. **Every rule and rate row carries provenance:** `source` (corpus file), `page`, `effective_from`,
   `effective_to`, `verified_by`, `verified_on`. A rule without all six must not ship.
5. **RoSCTL excludes RoDTEP.** If RoSCTL applies to a line (Ch. 61/62/63 with a valid RoSCTL rate),
   RoDTEP on that line is ineligible with reason code `ROSCTL_EXCLUSIVE`.
6. **Validity horizon.** For any shipping bill date after **2026-12-31**, the engine does not return an
   amount: it returns status `"validity must be confirmed"` for that scheme line.
7. **No rate found means no amount.** Never fall back to a nearby HS code, an older notification or a guess.
8. LLM explanations may only cite retrieved chunk ids and may only contain numbers present in the
   engine's output (enforced in `backend/app/explain/`).
9. `data/corpus/**` is read-only. Never edit, rename or regenerate corpus PDFs.
10. Don't read or print `.env`. Config keys are documented in `.env.example`.

## Folder map
```
SPEC.md                 product spec (scope, API §7, rules §6, test set §9)
data/corpus/            source PDFs: Drawback, FTP 2023 + HBP, RoDTEP, RoSCTL (read-only)
data/rates/             extracted, hand-reviewed rate CSVs with provenance columns
data/testset/           synthetic shipments + expected.json (golden set)
backend/app/
  api/ models/          FastAPI routers, Pydantic models (shared schema)
  extraction/ normalise/  PDF text (PyMuPDF/Docling), LLM extraction, span verification
  rules/                deterministic rules engine + rule catalogue
  rates/                rate repository, validity-date logic
  retrieval/ explain/   hybrid search (pgvector + FTS + RRF), grounded explanations
  llm/                  LLMClient adapter, providers, response cache
backend/ingest/         corpus → chunks/embeddings; tables → data/rates/
frontend/               UI (Amar), codes against the OpenAPI at /docs
tests/                  pytest suite (unit, API, golden)
```

## Conventions
- Python 3.11+, Pydantic v2, type hints everywhere. Rules are pure functions; I/O goes through repositories.
- Each rule has ≥1 positive and ≥1 negative test; date boundaries (day before / on / after) are tested.
