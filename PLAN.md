# PLAN — ExportPilot build plan

> This plan sits under `SPEC.md` (what we build) and `CLAUDE.md` (hard rules). Where the two disagreed,
> this plan follows **CLAUDE.md**. Each case is listed in §0, and SPEC.md should be updated to match.
> The plan contains **no rates, caps, HS-to-tariff mappings or notification numbers** except corpus file
> names. Every number comes from `data/rates/*.csv`.

**Clock.** `H0` = the kickoff where this plan is accepted. `S` = submission time (open question Q2).
Checkpoints are given as `H+n`. If fewer hours remain, compress them proportionally and apply the SPEC §11 cut-line.
There are no other changes.

---

## Status update, 2026-12-12 (later): backend B1–B7 and S5/S6 done (Shubham)

- **Run it:** `uvicorn app.main:app --reload --app-dir backend` → http://localhost:8000/docs. `POST /api/v1/demo/testset/T1` loads a golden case, then `POST /api/v1/shipments/demo-t1/evaluate`.
- **Done:**
  - B1: skeleton, compose, `.env.example`.
  - B2: models; `docs/openapi.json` snapshot test.
  - B3/B7: every SPEC §7 endpoint is live; `report.pdf` returns 501 `NOT_IMPLEMENTED`.
  - B4: `CsvRateRepository` plus `migrations/001_init.sql`.
  - B5: registry and engine.
  - B6: 7 mismatch rules, 5 compliance rules and the checklist.
  - B8: `POST /shipments/{id}/documents` and `PATCH /documents/{id}/fields` wired to `extract()` + `build_shipment()`, with `T1` 4-PDF API test green.
  - B9: `POST /api/v1/ask` wired to hybrid retrieval + grounded `explain()` (uses configured `LLMClient` when non-fake, else deterministic template).
  - S5/S6: `rules/catalogue/eligibility.py`.
- **Tests:** `pytest -q` → 229 pass, including all 13 golden cases with exact `Decimal` amounts.
- **For Amar:** code against `docs/openapi.json`; mock data is in `data/api_examples/` (regenerate with `python scripts/export_openapi.py`). Money is a JSON **string**.
- **Choices to review:**
  - **No Docker on this machine.** The API reads the CSVs and keeps shipments in memory. The SQL schema exists but is unused.
  - **Every rule cites the corpus** (CLAUDE.md rule 4). The registry and the rate loader refuse any source that is not listed in `data/manifest.csv`. Mismatch rules cite FTP 2023 para 8.02(a) (the shipping bill must state value/quality/description in accordance with the export contract), 77/2023 notes (4)/(5), the JNCH Drawback FAQ and HTE (CIF). Compliance rules cite FTP 2.05(a) (IEC) and the DGFT MSME handbook p11 (GSTIN, AD code). All quotes were checked against page images.
  - **Dropped, because the corpus does not support them:** MM-INCO-001 (G15), CMP-CLAIM-001 for RoSCTL/Drawback (G5), and IEC/GSTIN format and check-character checks (G16). **Restored (2026-12-12, 4 official docs added):** CMP-LUT-001 (blocker; Notf. 37/2017-CT + Circular 8/8/2017-GST) and CMP-CLAIM-001 for RoDTEP (blocker; Customs PN 01/2021 + PN 34/2021). CMP-AD-001 is a **warning**: the corpus only says the AD code "may be noted".
  - The checklist cites FTP 2.06(a) (bill of lading, invoice cum packing list, shipping bill), Drawback FAQ (purchase order optional), GST LUT (required when IGST is not paid), and Customs PN 01/2021 + 34/2021 (`rodtep_declaration`). No authorisation-copy items.
  - Q9: a cap that cannot be applied (no quantity, or a UQC that differs from the cap's unit) gives `needs input` with the rate amount shown, never a silent uncapped amount.
  - Checks run only on document-mode shipments. Manual mode goes straight to incentives.
- **Harsh:** validators H3 are in `app/normalise/validators.py` (HS, UQC aliases, decimals, name normalisation; no IEC/GSTIN format checks, gap G16). Extend them there. `normalise/build.py::shipment_from_fixture` shows the `per_document` shape that extraction must produce.
- **Blocked on others:**
  - A4: `GET /shipments/{id}/report.pdf` returns 501 until PDF report generation lands.

## Status update, 2026-12-12: corpus work done (Shubham's S1–S8 inputs)

The corpus pass is finished. Where this plan and the corpus disagree, the corpus wins:

| Plan said | Use instead |
|---|---|
| `docs/corpus_findings.md`, `data/citations/citations.yaml` | `data/manifest.csv` (one row per corpus PDF), `data/rules/rules_candidates.json` (rules with source, page, verbatim quote, verification), `data/rules/extraction_gaps.md` (what the corpus cannot support) |
| Rate CSVs for whole chapters | `data/rates/{rodtep,rosctl,drawback}.csv` hold only the **21 rows the golden cases use**, each checked against its page image; `scheme_validity.csv` holds the validity windows; `hs_air_map.csv` maps HS → AIR tariff item (RoSCTL and Drawback are keyed on AIR items, not HS) |
| Drawback column A/B by Cenvat/ITC (R4), `CENVAT_UNKNOWN` | **77/2023 has a single rate column.** No A/B, no `CENVAT_UNKNOWN` refusal (gap G4) |
| RoSCTL rate row = one rate + cap | RoSCTL = **state (Schedule 1) + central (Schedule 2)**, each with its own rate and cap |
| RoDTEP valid through 2026 | Corpus covers 2025-10-01..2026-03-31 and 2026-10-01..2026-12-31. **April–September 2026 is missing** (Notification 74/2025-26 not in corpus) → `validity must be confirmed`, reason `VALIDITY_NOT_IN_CORPUS` (gap G2) |
| `test_citations.py` | `tests/unit/test_corpus_data.py` (span checks, provenance, golden totals; 41 tests) |
| Golden T1–T5, E1–E5 | Plus X1 (horizon), X2 (RoDTEP gap), X3 (horizon boundary). See `data/testset/README.md` |

Open questions answered by the corpus: Q5 (RoSCTL has a central/state split), Q6 (RoSCTL runs to 2026-12-31 with no gap; the hero demo is fine on any SB date from 2026-10-01 to 2026-12-31), Q7 (EPCG is not a RoDTEP exclusion; 4RE is in force for AA/SEZ/EOU), Q8 (AA/DFIA/EOU/SEZ exports get no AIR drawback; there is no column A/B), Q10 (CMP-CLAIM restored for RoDTEP via Customs PN 01/2021 + 34/2021; RoSCTL still open under G5), Q11 (`41_Notification_2026_27` ends on 2026-12-31). Q3 (SB vs LEO date) remains open.

---

## 0. Decisions where SPEC.md and CLAUDE.md differ

| # | SPEC.md says | We do (per CLAUDE.md) |
|---|---|---|
| D1 | Rate rows carry `source_doc, source_ref, valid_from, valid_to` | Every rule and rate row carries **`source, page, effective_from, effective_to, verified_by, verified_on`** (+ `notification_ref`). The registry and loader reject rows that are missing any of them |
| D2 | Reason code `CH6x_ROSCTL_EXCLUSIVE` | Reason code **`ROSCTL_EXCLUSIVE`** |
| D3 | `IncentiveLine.eligible: bool`, `amount: Decimal` (never null) | `IncentiveResult.status` enum, and **`amount: Decimal \| None`**. "Validity must be confirmed", "no rate found" and "needs input" all return no amount |
| D4 | No validity horizon | SB date **after 2026-12-31** → status `"validity must be confirmed"` and no amount, checked **before** any rate lookup |
| D5 | Tests in `backend/tests/` | Tests in **`tests/`** at the repo root (`tests/conftest.py` already exists) |
| D6 | Team of 4 | Team of 5 (§4). Name mapping: T3 → Shubham + Shivam, T4 → Harsh |
| D7 | Schema names `FieldValue`, `Finding`, `IncentiveLine` | Renamed **`ExtractedField`, `ValidationFinding`, `IncentiveResult`** (used in this plan and in code) |

---

## 1. Folder structure

The `app/` package lives at `backend/app/` because that is where the commands in CLAUDE.md point (`--app-dir backend`).

```
/
├─ SPEC.md  CLAUDE.md  PLAN.md
├─ pyproject.toml              # deps, ruff, pytest config               (Backend, H+2)
├─ docker-compose.yml          # pgvector/pgvector:pg16 + api            (Backend, H+2)
├─ .env.example                # LLM_PROVIDER, *_API_KEY, DATABASE_URL   (Backend, H+2)
├─ Makefile                    # make test | eval | load-rates | ingest  (Shivam, H+20)
│
├─ backend/
│  ├─ app/
│  │  ├─ main.py
│  │  ├─ api/                  # routers per §7 of SPEC                  Backend
│  │  ├─ models/               # ALL shared Pydantic schemas (§2)        Backend (frozen H+3)
│  │  ├─ llm/                  # LLMClient protocol, gemini/groq/fake, cache   Harsh
│  │  ├─ extraction/           # PyMuPDF text, per-doc schemas, span verify    Harsh
│  │  ├─ normalise/            # parsers, validators, build_shipment()         Harsh
│  │  ├─ rates/                # RateRepository (CSV + SQL), validity lookup   Backend
│  │  ├─ rules/
│  │  │  ├─ registry.py        # @rule decorator, provenance enforcement       Backend
│  │  │  ├─ engine.py          # evaluate(shipment, repo) → EvaluationResult   Backend
│  │  │  └─ catalogue/
│  │  │     ├─ checklist.py    # CL-*                                          Backend
│  │  │     ├─ mismatch.py     # MM-*                                          Backend
│  │  │     ├─ compliance.py   # CMP-*                                         Backend
│  │  │     └─ eligibility.py  # EL-*, AMT-*  (R1–R4, R6)                      Shubham
│  │  ├─ retrieval/            # chunker, embed, hybrid search, RRF, citation resolver   Shivam
│  │  ├─ explain/              # prompts, post-checks, templated fallback              Shivam
│  │  └─ report/               # HTML template + PDF render                            Amar
│  ├─ ingest/                  # corpus_ocr → chunks/embeddings; CSV → DB        Shivam / Backend
│  └─ migrations/              # SQL schema                                      Backend
│
├─ scripts/
│  ├─ ocr_corpus.py            # exists: data/corpus → data/corpus_ocr
│  ├─ extract_rates.py         # Docling tables → draft CSVs (then hand-reviewed)      Shubham
│  ├─ render_testset_pdfs.py   # shipment.json → 4 synthetic PDFs                       Harsh
│  ├─ eval_retrieval.py        # hit@5 on data/eval/retrieval_qa.jsonl                  Shivam
│  └─ eval.py                  # `make eval`: golden + extraction + retrieval table     Shivam
│
├─ data/
│  ├─ corpus/                  # READ-ONLY source PDFs
│  ├─ corpus_ocr/              # gitignored; regenerate with scripts/ocr_corpus.py
│  ├─ rates/                   # rodtep.csv, rosctl.csv, drawback.csv, hs_drawback_map.csv   Shubham
│  ├─ citations/citations.yaml # citation key → source, page, verbatim quote               Shubham
│  ├─ testset/<case_id>/       # shipment.json, expected.json, docs/*.pdf                   Shubham (+Harsh PDFs)
│  ├─ eval/retrieval_qa.jsonl  # ~20 question → source/page pairs                           Shivam
│  └─ api_examples/            # one JSON response per endpoint, for Amar's mocks            Backend
│
├─ docs/
│  ├─ openapi.json             # committed snapshot; a test fails if it drifts         Backend
│  └─ corpus_findings.md       # answers to SPEC §13, each with file + page + quote    Shubham
│
├─ tests/
│  ├─ conftest.py              # exists (offline fake LLM, path fixtures)
│  ├─ unit/{models,rates,rules,normalise,extraction,retrieval,explain,llm,report}/
│  ├─ api/                     # FastAPI TestClient
│  ├─ db/                      # @pytest.mark.db
│  └─ golden/                  # @pytest.mark.golden, iterates data/testset/*
│
└─ frontend/                   # Amar (see Q4: in-repo vs separate repo)
```

---

## 2. Pydantic schemas (`backend/app/models/`)

These are written as interface definitions, not final code. Owner: Backend. **Frozen at H+3**. After that, changes need a PR that every consumer acknowledges, because `docs/openapi.json` changes with them.

```python
# common.py
Money = Decimal          # never float; built from str; validators reject float input
DocType = Literal["invoice", "packing_list", "shipping_bill", "purchase_order"]
Scheme = Literal["RoDTEP", "RoSCTL", "Drawback"]

class Provenance(BaseModel):                 # CLAUDE.md rule 4: all six required
    source: str                              # corpus path, e.g. "RoDTEP/Appendix+4R+wef+10th+October+2024.pdf"
    page: int                                # 1-based page in that PDF
    effective_from: date
    effective_to: date | None                # None = open-ended
    verified_by: str                         # person who checked it against the PDF page
    verified_on: date
    notification_ref: str | None = None      # as printed in the document

class Citation(BaseModel):
    key: str                                 # key in data/citations/citations.yaml
    source: str; page: int
    quote: str                               # verbatim, span-checked against the page text
    chunk_id: int | None = None              # filled by the retrieval resolver
```

```python
# rule.py
class Rule(BaseModel):
    id: str                                  # "MM-QTY-001", "EL-ROSCTL-EXCL", ...
    area: Literal["checklist", "mismatch", "compliance", "eligibility", "amount"]
    severity: Literal["blocker", "warning", "info"]
    title: str                               # template, e.g. "Quantity differs: {a_doc} {a} ≠ {b_doc} {b}"
    applies_to: list[Scheme] | None          # None = all
    hs_chapters: list[str] | None            # e.g. ["61","62","63"]; None = all
    cites: list[str]                         # citation keys (≥1 for eligibility/amount/compliance)
    provenance: Provenance                   # registry refuses to register without it
    version: str                             # bump when logic changes; part of engine_version
```

```python
# document.py
class ExtractedField(BaseModel, Generic[T]):
    value: T | None
    raw_text: str | None                     # value as printed, before normalisation
    confidence: float                        # 0–1; the only float allowed (not money)
    source: Literal["manual", "pdf_text", "docling", "ocr", "vision"]
    doc_id: str | None; page: int | None
    snippet: str | None                      # exact source text
    verified_in_source: bool                 # snippet found in PyMuPDF text; False → confidence ≤ 0.3
    user_edited: bool = False                # PATCH sets source="manual", confidence=1

class Document(BaseModel):
    id: str; shipment_id: str; doc_type: DocType
    filename: str; sha256: str; pages: int
    input_mode: Literal["pdf_text", "ocr", "vision"]
    status: Literal["processing", "extracted", "failed"]
    fields: dict[str, ExtractedField]        # keyed by field path, see §6.3
    warnings: list[str]
    uploaded_at: datetime
```

```python
# shipment.py
class Party(BaseModel):
    name: ExtractedField[str]; address: ExtractedField[str]; country: ExtractedField[str]
    iec: ExtractedField[str] | None; gstin: ExtractedField[str] | None; ad_code: ExtractedField[str] | None

class LineItem(BaseModel):
    line_no: int
    description: ExtractedField[str]; hs_code: ExtractedField[str]          # normalised to 8 digits
    quantity: ExtractedField[Decimal]; uqc: ExtractedField[str]             # canonical unit (KGS, NOS, ...)
    unit_price: ExtractedField[Decimal]; amount: ExtractedField[Decimal]
    fob_inr: ExtractedField[Decimal] | None                                 # per-line FOB from SB
    net_weight_kg: ExtractedField[Decimal]; gross_weight_kg: ExtractedField[Decimal]

class Shipment(BaseModel):
    id: str; label: str
    mode_of_input: Literal["manual", "documents"]
    exporter: Party; consignee: Party
    destination_country: str; transport_mode: Literal["sea", "air", "road", "rail"]
    incoterm: ExtractedField[str]; currency: ExtractedField[str]
    invoice_value: ExtractedField[Decimal]; freight: ExtractedField[Decimal]; insurance: ExtractedField[Decimal]
    fob_inr: ExtractedField[Decimal]
    sb_number: ExtractedField[str]; sb_date: ExtractedField[date]
    igst_payment: ExtractedField[Literal["LUT", "IGST_PAID"]]; lut_ref: ExtractedField[str]
    schemes_declared: ExtractedField[list[Scheme]]
    authorisations: list[Literal["AA", "EPCG", "EOU", "SEZ", "DFIA"]]
    cenvat_itc_availed: bool | None                    # informational only: 77/2023 has no column A/B
    is_reexport: bool
    items: list[LineItem]
    per_document: dict[DocType, dict[str, ExtractedField]]   # raw per-doc values for MM-* rules
```

```python
# results.py
class FieldRef(BaseModel):
    doc_type: DocType | Literal["manual"]; field_path: str
    value: str | None; page: int | None; snippet: str | None

class ValidationFinding(BaseModel):
    rule_id: str; rule_version: str
    area: Literal["checklist", "mismatch", "compliance", "eligibility"]
    severity: Literal["blocker", "warning", "info"]
    title: str; detail: str                  # templated from values; never written by the LLM
    line_no: int | None
    evidence: list[FieldRef]
    suggested_fix: str | None
    citations: list[Citation]

IncentiveStatus = Literal["eligible", "ineligible", "validity must be confirmed", "no rate found", "needs input"]

class IncentiveResult(BaseModel):
    scheme: Scheme; line_no: int; hs_code: str
    status: IncentiveStatus
    reason_codes: list[str]                  # ROSCTL_EXCLUSIVE, REEXPORT, NO_RATE_ROW, HORIZON, ...
    basis: Literal["4R", "4RE", "A", "B"] | None
    rate_pct: Decimal | None; cap_per_unit: Decimal | None; uqc: str | None
    fob_inr: Decimal | None; quantity: Decimal | None
    amount_by_rate: Decimal | None; amount_by_cap: Decimal | None
    amount: Decimal | None                   # None unless status == "eligible"
    binding: Literal["rate", "cap", "none"]
    rate_row_id: str | None                  # e.g. "rodtep.csv#r0412"
    provenance: Provenance | None            # copied from the rate row
    citations: list[Citation]
    trace: list[str]                         # human-readable steps, in order
    warnings: list[str]                      # e.g. "cap not applied: unit mismatch (KGS vs PCS)"

class EvaluationResult(BaseModel):
    shipment_id: str
    findings: list[ValidationFinding]        # sorted blocker → warning → info
    incentives: list[IncentiveResult]
    totals: dict[Scheme | Literal["total"], Decimal]   # only status=="eligible" lines
    totals_partial: bool                     # True if any line has no amount
    summary: dict[Literal["blockers", "warnings"], int]
    engine_version: str; inputs_hash: str; evaluated_at: datetime
```

---

## 3. Rules-engine flow for one shipment

`evaluate(shipment, rate_repo, today) -> EvaluationResult` is a pure function apart from the read-only `rate_repo`. Each step adds to `findings` / `incentives` and appends to `trace`.

```
 0. Snapshot     inputs_hash = sha256(canonical JSON of shipment); engine_version = hash of all rule versions
 1. Checklist    CL-* → findings(area="checklist")
 2. Mismatch     MM-VAL, MM-QTY, MM-HS, MM-WT, MM-CONS, MM-FOB over shipment.per_document (MM-INCO dropped: G15)
                 (values already normalised by Harsh's normalise/, exact compare)
 3. Compliance   CMP-IEC, CMP-GSTIN (missing only), CMP-AD (warning), CMP-LUT (blocker)
 4. Rate date    rate_date = sb_date (manual mode: user's expected date, else `today`)
                 → missing → every scheme line "needs input" (MISSING_SB_DATE); jump to 9
 5. HORIZON GATE rate_date > 2026-12-31 → every scheme line status "validity must be confirmed",
                 reason HORIZON, amount None, NO rate lookup; jump to 8
 6. Per line item, per scheme:
    6a RoSCTL (R2)   chapter ∈ {61,62,63}?
                      ├─ no  → no RoSCTL line
                      └─ yes → repo.rosctl(hs, rate_date)
                               ├─ row  → RoSCTL candidate; RoDTEP line = "ineligible" [ROSCTL_EXCLUSIVE]
                               └─ none → RoSCTL "no rate found" [NO_RATE_ROW];
                                         RoDTEP treatment = per corpus (Q6), encoded rule, not a guess
    6b RoDTEP (R1)   unless already excluded by 6a:
                      is_reexport               → "ineligible" [REEXPORT]
                      ineligible category hit   → "ineligible" [<category code from corpus>]
                      AA / EOU / SEZ            → repo.rodtep(hs, "4RE", rate_date); none → "ineligible" [NO_4RE_ROW]
                      EPCG                      → as encoded from corpus (Q7)
                      otherwise                 → repo.rodtep(hs, "4R", rate_date); none → "no rate found"
    6c Drawback (R4) repo.drawback_item(hs) none → "no rate found" [NO_DBK_MAPPING]
                      repo.drawback(item, rate_date); none → "no rate found"   (single column in 77/2023)
                      AA / other conditions from csnt77-2023 + csnt33-2024 (Q8)
    6d Amount (R3)   for each candidate:
                      FOB missing                → "needs input" [MISSING_FOB]
                      amount_by_rate = rate_pct/100 × fob_inr
                      cap present & qty present & qty.uqc == cap.uqc → amount_by_cap = cap × qty
                      cap present & (qty missing or unit differs)    → warning, cap not applied (Q9)
                      amount = min(available); binding = which one; status "eligible"
                      Decimal throughout, no rounding (rounding happens at display only)
 7. Claim check  CMP-CLAIM-001: RoDTEP eligible & not declared on SB -> blocker finding (amount still shown; Customs PN 01/2021 + 34/2021)
 8. Totals       sum only lines whose status is "eligible"; totals_partial = any other status present
 9. Audit        persist {rule_id, rule_version, engine_version, inputs_hash, output} per rule fired
```

**Refusals: the cases where the engine returns no amount (CLAUDE.md rules 6–7).**

| Condition | Status | Reason code |
|---|---|---|
| SB date > 2026-12-31 | `validity must be confirmed` | `HORIZON` |
| No rate row valid on `rate_date` for that exact HS and basis | `no rate found` | `NO_RATE_ROW` / `NO_4RE_ROW` |
| HS not mapped to a drawback tariff item | `no rate found` | `NO_DBK_MAPPING` |
| HS not a valid 8-digit code | `needs input` | `INVALID_HS` |
| SB date or FOB missing | `needs input` | `MISSING_SB_DATE` / `MISSING_FOB` |
| Documents disagree on the HS code | `needs input` | `HS_CONFLICT` |
| RoDTEP SB date in a window the corpus does not cover | `validity must be confirmed` | `VALIDITY_NOT_IN_CORPUS` |
| RoSCTL applies to the line | RoDTEP `ineligible` | `ROSCTL_EXCLUSIVE` |

The engine never falls back to a nearby HS code, a shorter HS prefix, an older notification or a default column.

---

## 4. Owners

| Owner | Area | Critical path? |
|---|---|---|
| **Shubham** | Corpus verification, rate CSVs, citations, eligibility rules, golden cases | **Yes**: rates and expected amounts gate everything |
| **Shubham** (Backend/rules) | Repo, models, API, rate repository, engine, mismatch/compliance rules | Yes: contracts at H+3 |
| **Shivam** | Chunking, hybrid retrieval, citation resolver, explain + post-checks, `make eval` | No |
| **Harsh** | LLM adapter, OCR, extraction, span verification, validators/normalisers, synthetic PDFs | Validators by H+6 |
| **Amar** | UI, PDF report, demo | No |

## 5. Tasks

Checkpoint = the hour by which the named test passes on `main`.

### Shubham: corpus, rules, golden cases

| # | Task | Inputs | Outputs | Test that proves it | Done by |
|---|---|---|---|---|---|
| S1 | Answer SPEC §13 open items | `data/corpus/`, `data/corpus_ocr/` | `docs/corpus_findings.md`: answer + file + page + verbatim quote per item | `tests/unit/test_citations.py`: each quote is found (normalised) in the PyMuPDF text of its cited page | **H+4** |
| S2 | Citation registry | S1 | `data/citations/citations.yaml` | Same span test; every `Rule.cites` key exists in the file | H+4, grows |
| S3 | Rate CSVs, textiles (Ch. 50–63): 4R, 4RE, RoSCTL, Drawback, HS→DBK map | Docling output from `scripts/extract_rates.py`, then hand review | `data/rates/*.csv` (format §6.1) | `tests/unit/rates/test_rate_csvs.py`: header, all 6 provenance fields non-empty, values parse as `Decimal`, 8-digit HS, no overlapping validity windows per key; **spot-check**: 10 random rows per file have value strings on their cited page | **H+8** |
| S4 | Rate CSVs, engineering (Ch. 72, 73, 84, 85) | Same | Same files | Same tests | H+12 |
| S5 | Eligibility rules R2 (RoSCTL exclusivity), R6 (validity), R3 (amount/cap) | S1–S3, engine registry (B5) | `rules/catalogue/eligibility.py` | `tests/unit/rules/test_el_rosctl.py`, `test_amount.py`: positive + negative, day before/on/after `effective_from`/`effective_to` and 2026-12-31/2027-01-01 | **H+12** |
| S6 | Eligibility rules R1 (exclusions, 4R vs 4RE, EPCG), Drawback conditions (AA/DFIA/EOU/SEZ) | S1 answers to Q6–Q8 | same file | `test_el_rodtep.py`, `test_el_drawback.py`: one test per reason code | H+16 |
| S7 | Golden cases T1, E1 (JSON only) | S3 rows | `data/testset/{T1,E1}/shipment.json`, `expected.json` with the hand calculation in `worked` | `tests/golden/test_schema.py`: files parse into `Shipment` / expected schema | **H+6** |
| S8 | Remaining golden cases T2–T5, E2–E5, plus X1 (SB date 2027-01-05 → horizon), X2 (HS with no rate row), M1–M2 (manual mode) | S3–S4 | `data/testset/*` | `tests/golden/test_golden.py`: engine output == expected (rule ids, statuses, exact `Decimal` amounts) | H+14 (JSON), **H+24** (green) |

### Shubham (Backend/rules): API, engine

| # | Task | Inputs | Outputs | Test | Done by |
|---|---|---|---|---|---|
| B1 | Skeleton: pyproject, Compose, `.env.example`, FastAPI, `/health` | — | runnable app | `tests/api/test_health.py` | **H+2** |
| B2 | All schemas in §2 + validators (reject float money, require provenance) | §2 | `app/models/*`, `docs/openapi.json` | `tests/unit/models/test_models.py`; `tests/api/test_openapi_snapshot.py` (generated == committed) | **H+3** |
| B3 | Stub API: every SPEC §7 endpoint returns a fixture | B2 | `app/api/*` stubs, `data/api_examples/*.json` | `tests/api/test_stubs.py`: each response validates against its model | **H+4** |
| B4 | `RateRepository`: CSV-backed (tests) + SQL (app), loader, migrations | S3 format | `app/rates/`, `migrations/`, `make load-rates` | `tests/unit/rates/test_validity.py`: day before/on/after; no row → `None`; no prefix fallback; loader rejects a row missing provenance | H+8 |
| B5 | Registry + engine orchestration (§3), horizon gate, refusals, audit, totals | B2, B4 | `rules/registry.py`, `rules/engine.py` | `tests/unit/rules/test_engine.py`: rule without provenance fails to register; 2026-12-31 → amount, 2027-01-01 → `validity must be confirmed` with no repo call; same input → same `inputs_hash` and output; partial totals | **H+10** |
| B6 | Checklist, mismatch and compliance rules | Harsh's H3 validators | `catalogue/{checklist,mismatch,compliance}.py` | `tests/unit/rules/test_mm_*.py`, `test_cmp_*.py`, `test_cl_*.py`: positive + negative per rule | H+14 |
| B7 | Real endpoints: shipments CRUD, `evaluate`, `rates/lookup` | B4–B6 | live API | `tests/api/test_evaluate_manual.py`: M1/T1 manual-mode run returns expected | **H+12** |
| B8 | Documents endpoints wired to extraction + `build_shipment` | Harsh H4/H5 | upload → extract → evaluate | `tests/api/test_t1_documents.py` (cached LLM): T1 from PDFs == T1 expected | H+18 |
| B9 | `/ask` wiring, bug-fixes from `make eval` | Shivam V5 | — | golden suite green | H+24 |

### Shivam: RAG, eval

| # | Task | Inputs | Outputs | Test | Done by |
|---|---|---|---|---|---|
| V1 | Chunker (section/para-aware, table summary chunks) | `data/corpus_ocr/` | `ingest/chunk.py` → `data/processed/chunks.jsonl` | `tests/unit/retrieval/test_chunker.py`: no table row split, page ranges set, size bounds, `section_path` present | H+6 |
| V2 | Embeddings + pgvector + FTS (english + simple) + RRF | V1, B1 DB | `retrieval/search.py`: `search(q, scheme=None, k=5)` | `tests/unit/retrieval/test_rrf.py` (pure); `tests/db/test_search.py` | H+10 |
| V3 | Retrieval eval set + hit@5 | corpus | `data/eval/retrieval_qa.jsonl` (~20), `scripts/eval_retrieval.py` | hit@5 ≥ 0.85 printed | H+12 |
| V4 | Citation resolver: citation key → chunk id | S2, V2 | `retrieval/citations.py` | `tests/db/test_citation_resolve.py`: every key resolves to a chunk containing its quote | H+14 |
| V5 | Explain + post-checks + templated fallback | Harsh H1, V2, `EvaluationResult` | `explain/`: `explain(question, facts, chunks) -> Explanation` | `tests/unit/explain/test_postcheck.py`: number not in facts → rejected; chunk id not in context → rejected; 2nd failure → template; low RRF → "couldn't find this" | **H+16** |
| V6 | `make eval`: golden recall/precision, amount match, extraction accuracy, hit@5 | S8, H4, V3 | `scripts/eval.py`, `Makefile`, `eval/report.md` | Runs from clean checkout and prints the table | H+20 |

### Harsh: OCR, extraction, validators

| # | Task | Inputs | Outputs | Test | Done by |
|---|---|---|---|---|---|
| H1 | `LLMClient` protocol + fake + Gemini/Groq providers + cache + failover | SPEC §4.2 | `app/llm/` | `tests/unit/llm/test_cache.py`, `test_fake.py`, `test_repair_retry.py` (invalid JSON → one retry → raise) | **H+4** |
| H2 | Synthetic PDF renderer (with planted per-doc overrides) | `shipment.json` (S7) | `scripts/render_testset_pdfs.py` → `data/testset/<id>/docs/*.pdf` | `tests/unit/test_render.py`: PyMuPDF text of each PDF contains every field value it was given | H+8 (T1), H+16 (all) |
| H3 | Parsers + validators + normalisers: IEC, GSTIN checksum, HS (8-digit), dates, `Decimal` parse, unit aliases, party-name normaliser | SPEC §6.4 tables | `app/normalise/validators.py`, `normalisers.py` | `tests/unit/normalise/test_validators.py`: synthetic valid/invalid GSTIN, IEC length, unit aliases, name suffixes | **H+6** |
| H4 | Per-doc extraction schemas + PyMuPDF text + LLM extraction + span verification | H1, H2 PDFs | `app/extraction/` → `Document` | `tests/unit/extraction/test_span_verify.py` (no snippet → ≤ 0.3, `verified_in_source=False`); T1 field accuracy ≥ 95% with cached responses | H+12 (invoice, PL), **H+16** (SB, PO) |
| H5 | `build_shipment(manual, documents) -> Shipment` | H3, H4 | `app/normalise/build.py` | `tests/unit/normalise/test_build_shipment.py`: per_document kept, user edits win, provenance carried | H+14 |
| H6 | Scanned path (ocrmypdf / vision), **cut-line #1** | `scripts/ocr_corpus.py` patterns | `input_mode="ocr"/"vision"`, confidence-capped | T1 phone-photo variant extracts with "lower confidence" flags | H+22 or cut |

### Amar: UI, PDF report, demo

| # | Task | Inputs | Outputs | Test | Done by |
|---|---|---|---|---|---|
| A1 | Stepper (Setup → Checklist → Upload → Review → Results → Ask) on stubs | `docs/openapi.json`, `data/api_examples/` | screens | Types generated from `openapi.json` (`openapi-typescript`); `tsc` + `npm run build` pass | **H+8** |
| A2 | Upload + field review/edit (PATCH), confidence/unverified badges | B3 stubs | review screen | Click-through on T1 fixtures; edited field shows `manual` | H+14 |
| A3 | Results: blockers first, evidence + citation, incentive "how calculated" card, refusal statuses | `EvaluationResult` | results screen | Fixture with each `IncentiveStatus` renders; **no ₹ value shown when `amount` is null** | H+18 |
| A4 | PDF report (HTML template + WeasyPrint) | `EvaluationResult` | `app/report/` | `tests/unit/report/test_report.py`: every amount, rule id, notification ref and the disclaimer appear in the text of the generated PDF | H+22 (cut-line #2) |
| A5 | Ask panel, CHA shipment list | `/ask`, `GET /shipments` | screens | Against live API on T1 | H+22 |
| A6 | Demo script, 3 dry runs, backup video + screenshots | All | `docs/demo.md`, video | 3 clean hero-flow runs | **S−3 freeze**, S−1 video |

### Whole-team gates

| Hour | Gate |
|---|---|
| H+4 | Contracts frozen: models, OpenAPI snapshot, CSV header, `expected.json` shape, citation file format |
| H+12 | T1 **manual mode** end-to-end through the real engine and real rate rows |
| H+18 | T1 **from 4 PDFs** end-to-end; Amar on live API |
| H+24 | Golden set green; `make eval` table produced |
| S−3 | Feature freeze; only fixes from here |
| S−1 | Backup video recorded |

---

## 6. Interfaces between owners

### 6.1 Rate CSVs: Shubham → Backend (format frozen at H+4)

UTF-8, comma-separated, header row, ISO dates, empty cell = null, decimals as plain strings (no thousands separators, no `%`).

```
rodtep.csv       row_id,hs_code,appendix,rate_pct,cap_per_unit,uqc,notification_ref,source,page,effective_from,effective_to,verified_by,verified_on
rosctl.csv       row_id,hs_code,component,rate_pct,cap_per_unit,uqc,notification_ref,source,page,effective_from,effective_to,verified_by,verified_on
drawback.csv     row_id,tariff_item,description,uqc,rate_a_pct,cap_a,rate_b_pct,cap_b,notification_ref,source,page,effective_from,effective_to,verified_by,verified_on
hs_drawback_map.csv  hs_code,tariff_item,source,page,effective_from,effective_to,verified_by,verified_on
```

`row_id` stays stable across edits and is cited in `IncentiveResult.rate_row_id`. `component` in `rosctl.csv` holds the central/state split only if the notification has one (Q5).

### 6.2 Citations: Shubham → Backend, Shivam

```yaml
# data/citations/citations.yaml
- key: rodtep.ineligible.reexport
  source: Foreign Trade Policy/FTP2023_Chapter04.pdf
  page: <n>
  quote: "<verbatim text from that page>"
  verified_by: shubham
  verified_on: 2026-12-12
```

### 6.3 Extraction field paths: Harsh → Backend, Amar

`Document.fields` keys are dotted paths that match `Shipment` names. Item fields are indexed: `exporter.gstin`, `consignee.name`, `incoterm`, `invoice_value`, `freight`, `insurance`, `fob_inr`, `sb_number`, `sb_date`, `igst_payment`, `lut_ref`, `schemes_declared`, `items[0].hs_code`, `items[0].quantity`, `items[0].uqc`, `items[0].net_weight_kg`, and so on. `PATCH /documents/{id}/fields` takes the same keys: `{"items[0].quantity": "4800"}`. Values are strings; the server parses them.

Python call surfaces (frozen at H+4):

```python
extract(doc_bytes: bytes, doc_type: DocType, doc_id: str) -> Document                    # Harsh
build_shipment(manual: ShipmentCreate, documents: list[Document]) -> Shipment            # Harsh
evaluate(shipment: Shipment, rates: RateRepository, today: date) -> EvaluationResult      # Backend
RateRepository.rodtep(hs, appendix, on) / .rosctl(hs, on) / .drawback_item(hs) / .drawback(item, col, on)
    -> RateRow | None                                                                     # Backend
search(query: str, scheme: Scheme | None = None, k: int = 5) -> list[Chunk]               # Shivam
resolve_citation(key: str) -> Citation                                                    # Shivam
explain(question: str, facts: EvaluationResult, chunks: list[Chunk]) -> Explanation       # Shivam
render_report(result: EvaluationResult, shipment: Shipment) -> bytes                      # Amar
```

### 6.4 Golden case files: Shubham → Harsh (PDFs), Backend + Shivam (tests, eval)

```
data/testset/T1/
  shipment.json     # canonical Shipment input; per_document overrides plant the defects
  expected.json
  docs/invoice.pdf packing_list.pdf shipping_bill.pdf purchase_order.pdf   # rendered by H2
```

```json
{
  "case_id": "T1",
  "synthetic": true,
  "findings": [{"rule_id": "MM-QTY-001", "severity": "blocker", "line_no": 0}],
  "incentives": [
    {"scheme": "RoSCTL", "line_no": 0, "status": "eligible", "basis": null,
     "rate_row_id": "rosctl.csv#<id>", "binding": "rate", "amount": "<Decimal string>"},
    {"scheme": "RoDTEP", "line_no": 0, "status": "ineligible", "reason_codes": ["ROSCTL_EXCLUSIVE"], "amount": null}
  ],
  "worked": "hand calculation from the cited CSV row, shown step by step"
}
```

Precision rule: any finding the engine reports that is not listed in `findings` counts as a false positive.

### 6.5 API: Backend → Amar

- Endpoints exactly as in SPEC §7, base `/api/v1`. Response bodies are the §2 models.
- **Change from SPEC:** in `evaluate`, `incentives[].amount` can be `null`, and `status` replaces `eligible`.
- Money goes over the wire as **JSON strings** (`"12345.67"`), never numbers. The UI rounds half-up to ₹1 for display only.
- `docs/openapi.json` is committed, and a test fails if the generated spec drifts from it. `data/api_examples/<endpoint>.json` holds the response examples used for mocks.
- Errors use `{"error": {"code", "message", "details"}}`. Codes: `NOT_FOUND`, `VALIDATION`, `EXTRACTION_FAILED`, `LLM_UNAVAILABLE`.

---

## 7. Open questions and risks

### Open questions (owner · answer by)

| # | Question | Owner · by |
|---|---|---|
| Q1 | ~~Who is the Backend/rules owner?~~ **Answered 2026-12-12: Shubham** (also owns corpus, rules, golden cases) | done |
| Q2 | Exact submission time `S`, so H+n can be mapped to clock times | Team · H0 |
| Q3 | Relevant date per scheme: SB filing date or LEO date? `Shipment` has `sb_date` only | Shubham · H+4 |
| Q4 | Is `frontend/` in this repo (CLAUDE.md) or in Amar's separate repo (earlier decision)? This affects where the OpenAPI types are generated | Amar · H+2 |
| Q5 | RoSCTL central/state split: does the notification in force give separate components, or one rate? | Shubham · H+4 |
| Q6 | For Ch. 61–63 when no RoSCTL row is valid on the date: is RoDTEP available, and on what basis? The file name `Extension30sept26.pdf` hints at an end date. **If RoSCTL has lapsed, the hero demo (T1, "RoSCTL applies") needs an SB date inside the RoSCTL window.** Verify from the document text, not the file name | Shubham · H+4 |
| Q7 | EPCG treatment for RoDTEP, and whether 4RE is in force on the demo SB dates (`Notification No. 39`, `Notification+No.15+dt.+30.04.2026`, `41_Notification_2026_27`) | Shubham · H+4 |
| Q8 | Drawback conditions for AA/EPCG exports and the column A/B definitions (`csnt77-2023`, `csnt33-2024`, `Drawback_FAQs`) | Shubham · H+4 |
| Q9 | Cap with unit mismatch: SPEC returns the rate-based amount with a warning. That can **overstate** the claim, because the real amount is `min(rate, cap)`. Proposal: status `needs input` (reason `CAP_UNIT_MISMATCH`) with `amount_by_rate` shown as an upper bound, not as `amount` | Shubham + Backend · H+10 |
| Q10 | ~~CMP-CLAIM~~ Restored for RoDTEP via Customs PN 01/2021 + 34/2021; RoSCTL still open (G5) | Shubham · done (RoDTEP) |
| Q11 | Does `41_Notification_2026_27.pdf` move any validity beyond 2026-12-31? If it does, the horizon in CLAUDE.md rule 6 stays (it is a hard rule), but the UI message should name the notification | Shubham · H+4 |

### Risks

| Risk | Impact | Mitigation |
|---|---|---|
| **Shubham is the critical path** (corpus + CSVs + rules + golden) | Everything after H+8 slips | Shivam spot-checks CSVs H+6–H+10; Backend writes the R3 amount function from S5's tests; golden JSON for T1/E1 first |
| **Key notifications are scanned** (`Notification No. 39`, `Notification+No.15`, `Extension30sept26`, `Drawback_FAQs` were OCR'd per `ocr_log.csv`) | OCR can misread digits in rates or dates | Any value taken from an OCR'd file is checked by eye against the page image before `verified_by` is filled in; the spot-check test runs against the text, the eye check against the image |
| Docling table extraction on 4R/4RE/Drawback schedules is messy | CSVs late or wrong | In-scope chapters only; hand fixes are committed; the CSV test catches duplicates and overlapping validity windows |
| Today is 2026-12-12; the horizon is 2026-12-31 | Manual mode's default date of `today` works now, but any date after 31 Dec gives no amount | By design (X1 golden case). Demo SB dates are fixed in the golden files, not taken from `today` |
| Contract drift between 5 people | Integration breaks at H+12/H+18 | Freeze at H+4; OpenAPI snapshot test; models only in `app/models/`; Amar builds from generated types |
| Free-tier LLM quota/latency | Extraction or `/ask` fails during the demo | Cache keyed by `(provider, model, prompt_hash)`; pre-run all demo docs; fake provider in tests; backup video |
| Synthetic PDFs too clean | Extraction accuracy looks better than it would on real documents | Say so in the pitch; vary layouts across the 10 cases |
| A rule is encoded wrongly (legal nuance) | Wrong eligibility | Every rule cites a span-checked quote; joint review at H+4 with S1; "Not legal advice" disclaimer |
| SPEC.md and CLAUDE.md drift further | People build from different sources | Update SPEC.md with the decisions in §0 at H+1 (Shubham) |
