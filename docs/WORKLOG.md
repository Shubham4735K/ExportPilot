# Work log

A step-by-step record of what was done, why, and what was decided, to revise later.
Newest entries go at the bottom. Each entry: **what**, **why**, **files**, **decisions / open items**.

---

## 2026-12-11 — Project setup

- **What:** Wrote `SPEC.md` (scope, API, rule catalogue, test set) and `CLAUDE.md` (hard rules for the codebase). Added Claude Code settings and hooks: format on edit, run `pytest` on stop, deny edits to `data/corpus/**` and reads of `.env`. Added `.gitignore` and pytest `conftest.py`.
- **Why:** Fix the scope before building. Key choices: the users are MSME exporters; the product families are textiles (Ch. 50–63) and engineering (Ch. 72, 73, 84, 85); **rules decide, the LLM only extracts and explains**; rates come from tables, not RAG.
- **Commits:** `e41a7f4`, `35d0cc6`

## 2026-12-11 — Corpus OCR

- **What:** `scripts/ocr_corpus.py` writes an OCR'd copy of the corpus to `data/corpus_ocr/`. That folder is git-ignored and can be regenerated.
- **Why:** Some PDFs (e.g. RoDTEP 41/2026-27) have no usable text layer.
- **Commit:** `8e37ce0`

## 2026-12-12 — PLAN.md

- **What:** `PLAN.md` covers folder structure, Pydantic schemas, the engine flow for one shipment, tasks for 5 owners (inputs, outputs, proving test, checkpoint hour), interfaces between owners, and open questions and risks.
- **Why:** So the team can work in parallel against frozen interfaces.
- **Commit:** `926b29f`

## 2026-12-12 — Corpus pass: manifest, rules, rates, golden cases

- **What:**
  1. `data/manifest.csv`: one row per corpus PDF (notification number, dates, source URL).
  2. `data/rules/rules_candidates.json`: each rule with source, page, verbatim quote and verification status.
  3. `data/rules/extraction_gaps.md`: gaps G1–G13, i.e. what the corpus cannot support.
  4. Checked every shortlisted quote and all 21 rate rows against rendered page images (`scripts/render_page.py`).
  5. `data/rates/*.csv`: rate rows with all 6 provenance fields.
  6. 13 golden cases in `data/testset/` (T1–T5, E1–E5, X1–X3), with expected values computed by hand and cross-checked by `scripts/build_golden.py`.
  7. `tests/unit/test_corpus_data.py`: 41 tests.
- **Corpus findings that changed the plan:**
  - Drawback 77/2023 has **one rate column**. There is no column A/B and no `CENVAT_UNKNOWN` check.
  - RoSCTL = **state (Schedule 1) + central (Schedule 2)**, each with its own rate and cap, keyed on the AIR tariff item. Valid continuously until 2026-12-31.
  - RoDTEP: the corpus covers 2025-10-01..2026-03-31 and 2026-10-01..2026-12-31. **April–September 2026 is missing** (Notification 74/2025-26 is not in the corpus), so those dates get `validity must be confirmed` / `VALIDITY_NOT_IN_CORPUS`.
  - Appendix 4R applies to DTA exports; 4RE to AA/EOU/SEZ. EPCG is *not* a RoDTEP exclusion. Re-export and DFIA/SAA are excluded.
  - AA/DFIA/EOU/SEZ exports get no AIR drawback (77/2023 condition 9).
- **Problems hit:** The OCR misread notification numbers (e.g. "39/2024-25" came out as "31"), so they were fixed from page images. Five quotes don't match the text layer because of the two-column layout or OCR; they are listed in `TEXT_LAYER_EXCEPTIONS`.
- **Commit:** `3f41fa2`

## 2026-12-12 — Backend (Shubham took over the Backend/rules owner role)

- **What:**
  - **B1 skeleton:** `pyproject.toml`, `docker-compose.yml`, `.env.example`, `backend/app/config.py`.
  - **B2 models:** `backend/app/models/`. Money is a `Decimal`; floats are rejected; provenance is required; extra fields are forbidden.
  - **B4 rates:** `backend/app/rates/repository.py`. `CsvRateRepository` does exact lookups only (no prefix or nearby fallback), and overlapping rows are an error. `backend/migrations/001_init.sql` holds the Postgres schema for later.
  - **B5 engine:** `rules/registry.py` (a rule without provenance, or an unverified corpus rule, cannot register) and `rules/engine.py`. Each line goes through the gates in this order: missing SB date → horizon (after 2026-12-31) → HS conflict → invalid HS → RoSCTL → RoDTEP → Drawback.
  - **B6 checks:** `rules/catalogue/mismatch.py` (7 rules), `compliance.py` (5 rules) and `checklist.py`.
  - **S5/S6 eligibility:** `rules/catalogue/eligibility.py`.
  - **Validators (Harsh's H3):** `normalise/validators.py`. `normalise/build.py` turns golden fixtures or manual input into a `Shipment`.
  - **B3/B7 API:** `backend/app/main.py` and `backend/app/api/`: every SPEC §7 endpoint, the error envelope `{"error": {code, message, details}}`, and a `/demo/testset/{case}` loader.
  - **Contract for the UI:** `scripts/export_openapi.py` writes `docs/openapi.json` and `data/api_examples/*.json`.
  - **Tests:** 223 passing (golden, unit, API, OpenAPI snapshot).
- **Decisions:**
  - Docker is not installed, so the API runs on the CSV rate repository and an in-memory store. Postgres is for later.
  - ~~The mismatch and compliance rules cite `SPEC.md` as provenance.~~ Reversed in the next step: corpus citations only.
  - Q9: if a cap cannot be applied (quantity missing or unit mismatch), the result is `needs input` with the rate amount shown, never a silent uncapped amount.
  - Mismatch and compliance checks run only for document-based shipments. Manual mode goes straight to incentives.
  - `/ask` and `report.pdf` return 501 until V5 (Shivam) and A4 (Amar) land.
  - Uploads are stored but marked `failed` ("enter manually") until Harsh's extractor (H4/H5) lands.
- **Bug fixed:** in `shipment_from_fixture`, a missing FOB crashed the builder. Missing values now stay missing, so the engine reports `MISSING_FOB`.
- **Commit:** `d207ea6`

## 2026-12-12 — Corpus-only citations (user decision: CLAUDE.md rule 4 is right)

- **Decision (Shubham):** a rule may cite **only corpus files**. `SPEC.md` provenance is not allowed.
- **What:**
  - Searched the corpus (all 1,272 pages) for a basis for each of the 12 mismatch/compliance checks. Checked every new quote against the rendered page image.
  - Added verified candidates to `rules_candidates.json`: `SB-DECLARATION` (FTP 8.02(a), pp. 85–86), `DBK-UNIT-BASIS` (77/2023 notes 4–5), `DBK-CLASSIFICATION` and `DBK-PACKING-WEIGHT` (Drawback FAQ p3), `CIF-DEFINITION` (HTE p27), `IEC-REQUIRED` (FTP 2.05(a) p26), `GSTIN-REQUIRED` and `AD-CODE` (MSME handbook p11), `MANDATORY-EXPORT-DOCS` (FTP 2.06(a) p26), `DBK-CLAIM-DOCS` (FAQ p3). Gaps added: `CMP-LUT`, `MM-INCOTERM`.
  - `backend/app/corpus.py`: the corpus file list from `data/manifest.csv`. The registry refuses a rule or citation whose source is not in it, and every rule must cite. The rate loader does the same for every rate, window and mapping row.
  - `finding_rule(..., cites=[candidate ids])` replaces `project_provenance`. Findings and checklist items now carry corpus quotes.
  - Dropped: MM-INCO-001 (G15), CMP-LUT-001 (G14), CMP-CLAIM-001 (G5), IEC/GSTIN format and check-character validation (G16). CMP-AD-001 became a warning ("may be noted").
  - Checklist: FTP 2.06(a) documents (adds `bill_of_lading`, "not uploadable"); purchase order optional; LUT/declaration/authorisation items removed.
  - Golden: T5 has no finding now. E5's GSTIN defect changed from a bad check character to a missing GSTIN; CMP-AD-001 is a warning. No amounts changed.
  - Corpus-data test: the quote check also reads pypdfium2 text, which fixes two-column pages. 3 of 4 text-layer exceptions removed.
- **Tests:** all green (see commit).

---

## Open items

- [x] B8: wire document upload → extraction → `Shipment` (done after merging Harsh H1–H4 + Shivam H5–H6)
- [x] B9: wire `/ask` to retrieval + grounded explanation (done after merging Shivam's V1–V6)
- [x] ~~Decide: SPEC.md provenance for non-corpus rules~~ No: corpus only (see 2026-12-12 entry "Corpus-only citations")
- [ ] Decide: remove the redundant `Write(./data/corpus/**)` deny rule in `.claude/settings.json`
- [ ] Q3 (SB date vs LEO date) still open. Q10 answered: CMP-CLAIM dropped, no corpus basis (G5)
- [ ] Optional: add GST LUT / CBIC RoDTEP circular / ITC-HS to the corpus to restore CMP-LUT, CMP-CLAIM and format checks (G1, G5, G14, G16)
- [ ] Postgres repository once Docker is available

## 2026-12-12 — New corpus documents: LUT and RoDTEP claim restored

- **What:** Shubham moved 4 official documents into the corpus: `GST/notfctn-37-2017-central-tax.pdf`, `GST/master-circular-8-8-2017-GST-lut-bond.pdf`, `RoDTEP/air_pn_01_2021.pdf` (Bengaluru Customs PN 01/2021), `RoDTEP/mcc_pn_34_2021.pdf` (Mangaluru Customs PN 34/2021). Sources and SHA-256 are in `data/corpus_incoming/README.md`.
  - Added manifest rows and OCR copies, and verified the quotes on page images.
  - **CMP-LUT-001** is back (blocker). **CMP-CLAIM-001** is back as a **blocker for RoDTEP only**: "if RODTEPY is not specifically claimed in the Shipping Bill, no RoDTEP would accrue". The amount is still shown.
  - Checklist adds `lut` (when IGST is not paid) and `rodtep_declaration`. Golden T5 has CMP-LUT-001 again.
- **Still gaps:** G15 (Incoterm) and G16 (GSTIN/IEC format): no official source found.
- **Tests:** 229 passed.

## 2026-12-12 — Merged Shivam V1–V6 + wired `/ask` (B9)

- **What:**
  - Merged `origin/shivam` (`f0dfdd8`: chunker, hybrid retrieval, citation resolver, grounded `explain()`, eval scripts).
  - Built `data/processed/chunks.jsonl` (`1182` chunks across all 24 corpus PDFs including the 4 GST/RoDTEP additions) and ran `scripts/eval_retrieval.py` (`Hit@5 = 0.8750` across 24 cases).
  - Wired `POST /api/v1/ask` in `backend/app/api/routes.py` + `deps.py` (`get_retriever`, `get_llm_client`), enriching retrieval queries with active shipment `reason_codes`/`trace`/citations while keeping `explain()` strictly grounded in `EvaluationResult` + retrieved chunks.
  - Updated `docs/openapi.json` and `tests/api/test_api.py`.
- **Open:** `B8` (waiting on Harsh H5), `A4` (`report.pdf`), optional `LLMClient` hookup into `get_llm_client()` once Harsh's `app/llm/` lands.

## 2026-12-12 — Merged Harsh H1–H4 + Shivam H5–H6 + wired `B8`

- **What:**
  - Merged `origin/harsh-feature-ocr` (`7327184`: `app/llm/`, `app/extraction/`, `normalisers.py`, rendered `data/testset/*/docs/*.pdf`) and `origin/shivam-feature-h5` (`90d1b84`: `build_shipment()` + OCR/vision fallback).
  - Reconciled `backend/app/normalise/validators.py` (restored `_GSTIN_CHARS`/`_GSTIN_RE`/`_IEC_RE` for H3 standalone helpers while keeping `compliance.py` free of format checks per G16), added `pymupdf>=1.24` to `pyproject.toml`, and re-rendered `data/testset/E5/docs/*.pdf` to match `E5/shipment.json`.
  - Wired `B8` in `backend/app/api/routes.py` + `deps.py`: `upload_document` runs `extract()` (failing gracefully to `status="failed"` on unreadable files) and rebuilds `Shipment` via `build_shipment()`; `patch_document_fields` also rebuilds `Shipment`; `get_llm_client()` adapts `ProviderChain` to `ExplainLLMClient` when `LLM_PROVIDER != "fake"`.
  - Added end-to-end 4-PDF `T1` test in `tests/api/test_api.py`.
- **Open:** Amar's `frontend/` merge (`origin/amar_main`), `A4` (`report.pdf`), Postgres repository if Docker is used.
