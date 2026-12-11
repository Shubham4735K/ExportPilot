# SPEC — Export Compliance & Incentive Assistant (Logithon)

> **One line:** An assistant for Indian exporters that tells them which documents they need, catches mismatches and compliance gaps before Customs does, and estimates the RoDTEP / RoSCTL / Duty Drawback they can claim, with every decision traceable to a rule and a notification.

**Principle:** **Rules decide. The LLM extracts and explains.** The LLM never decides eligibility, never computes an amount, and never supplies a rate.

| | |
|---|---|
| Context | Logithon hackathon demo, built to production-grade engineering standards |
| Timeline | 2 days (from 2026-12-11) |
| Team | 4: Backend/Rules (you), Frontend (Amar), Corpus/RAG (T3), LLM extraction/Test set/Pitch (T4) |
| Starting point | Only `data/corpus/` (Drawback, FTP 2023 + HBP, RoDTEP, RoSCTL PDFs) |

---

## 1. Users

| Role | Priority | What they need | How the product serves them |
|---|---|---|---|
| **MSME exporter** (e.g. a Tiruppur garment unit, a Ludhiana/Rajkot engineering unit) | **Primary** | "What do I need, what's wrong, how much can I claim?" in plain language | Guided flow: Shipment → Checklist → Upload → Report |
| **CHA / freight forwarder** | Secondary | Speed, many shipments, mismatch detection | Same engine; shipment list view and dense findings table |
| **Export manager (mid/large co.)** | Tertiary (future) | Audit trail, reports | Comes almost free: every finding stores rule id, inputs and citation |

The demo uses a **single workspace** with no auth. Multi-tenancy is future scope.

---

## 2. Scope

### 2.1 Product families

| Family | HS chapters | Depth |
|---|---|---|
| **Textiles & apparel** | 50–63 (apparel 61, 62; made-ups 63) | **Deep**: all in-scope rules, RoSCTL vs RoDTEP, test cases |
| **Engineering goods** | 72, 73, 84, 85 | **Deep**: all in-scope rules, test cases |
| Everything else | any 8-digit ITC-HS | **Generic fallback**: rate lookup from tables plus mandatory-field checks. Shown with a "limited coverage" badge |

### 2.2 Documents

| Document | Status |
|---|---|
| Commercial invoice | **Core** |
| Packing list | **Core** |
| Shipping bill (or ICEGATE draft/checklist) | **Core** |
| Purchase order / sales contract | **Core** |
| Bill of lading / airway bill | Stretch |
| Certificate of origin | Stretch |

### 2.3 Input modes

- **(a) Digital PDFs** (text-extractable): primary path, PyMuPDF.
- **(c) Manual entry**: the user enters shipment details before any documents exist. This drives the checklist and incentive estimate.
- **(b) Scans/photos**: best effort through a vision-capable LLM. Clearly marked "lower confidence". **First thing cut** if time runs out.

### 2.4 Rules in scope (must-haves)

| # | Rule area | Notes |
|---|---|---|
| R1 | **RoDTEP exclusions**: Advance Authorisation, EOU/SEZ, EPCG-linked, re-exports; **Appendix 4R vs 4RE** rate selection | Ineligible categories encoded from FTP 2023 Ch. 4 + HBP 2023 + notifications in corpus |
| R2 | **RoSCTL vs RoDTEP exclusivity** for Ch. 61, 62, 63 | Show which scheme applies and why |
| R3 | **Per-unit value caps** (RoDTEP and Drawback) | `min(rate% × FOB, cap_per_unit × qty)` |
| R4 | **Drawback column A vs B** (Cenvat/ITC not availed vs availed) | User declares this; we explain the difference |
| R6 | **Rate validity by date** | The shipping bill date picks the notification in force (corpus has 2023 → 2026 notifications) |
| R8 | **Cross-document mismatches**: value, quantity, HS code, weight, consignee | Exact match after normalisation |
| R9 | **Incoterm mismatch** | e.g. CIF invoice vs FOB basis on SB; FOB reconciliation |
| R12 | **Mandatory fields**: IEC, AD code, GSTIN, LUT / IGST payment mode | Format validation (GSTIN checksum, IEC length, etc.) |

**Design decisions that follow from scope:**
- **No currency conversion (R7 out).** Incentives are computed from the **INR FOB on the shipping bill**, which is the legally relevant value. In manual mode the user enters FOB (INR).
- **No tolerance rules (R10 out).** Comparisons use **exact match after normalisation** (units, rounding to 2 dp, whitespace, case, punctuation in names/addresses). The normaliser is the one place tolerances get added later.

### 2.5 Future scope (explicitly out)

- R5 All-Industry-Rate vs Brand-Rate drawback (flag + guidance)
- R7 Currency conversion using the CBIC notified exchange rate
- R10 Configurable tolerances (e.g. ±0.5% weight)
- R11 HS plausibility (description vs declared HS: LLM suggests, rule flags)
- R13 FEMA realisation timeline reminders (9 months)
- R14 ITC-HS export policy check (restricted/prohibited/STE)
- Auth, multi-tenancy, batch upload for CHAs, ICEGATE/DGFT integration, Hindi and regional-language UI

---

## 3. Hero demo flow (3–5 min)

1. **Shipment setup.** "Cotton knitted T-shirts, HS 6109.10.00, to Germany, sea, FOB." → **Document checklist** with the reason for each document.
2. **Upload 4 documents.** Show extracted fields with **confidence and source snippet** (page + text).
3. **Mismatch report.** e.g. `Invoice qty 5,000 pcs ≠ Packing list 4,800 pcs` (**Blocker**); `Invoice CIF, SB declares FOB without freight/insurance deduction` (**Blocker**). Each has a suggested fix.
4. **Compliance.** e.g. `IGST not paid and no LUT reference` (**Blocker**); `AD code missing` (**Blocker**).
5. **Incentive estimate.** RoSCTL applies, RoDTEP does not (Ch. 61 exclusivity) + Drawback col. A. Shows **formula, rate, cap, which one bound, notification no., validity window**.
6. **"Ask why."** "Why can't I claim RoDTEP on this?" → grounded answer with citations to the corpus.
7. **Export PDF report.**

Second scenario (backup, ~1 min): an engineering-goods shipment (e.g. Ch. 84 pump) under **Advance Authorisation** → RoDTEP via Appendix 4RE (or ineligible, per the notification in force on the SB date) + Drawback rules.

---

## 4. Architecture

```
            ┌────────────────────────── Frontend (Amar) ──────────────────────────┐
            │  Next.js + shadcn (recommended; any framework that honours §7 API)  │
            └───────────────────────────────┬─────────────────────────────────────┘
                                            │ REST/JSON (§7)
┌───────────────────────────────────────────▼──────────────────────────────────────────┐
│ FastAPI app                                                                          │
│                                                                                      │
│  documents/        extraction/          normalise/        rules/          explain/   │
│  upload, store ─▶  PyMuPDF text  ─▶ LLM structured  ─▶  canonical   ─▶  deterministic ─▶ RAG + LLM
│                    (Docling fallback,   JSON + span      Shipment        engine:         narrative with
│                     vision LLM for      verification     model           Findings +      citations
│                     scans)                                               Incentives      (no new numbers)
│                                                                │                         │
│                                                      rates/ (SQL lookup)        retrieval/ (hybrid)
└────────────────────────────────────────────────────────────────┼─────────────────────────┼───────┘
                                                                  ▼                         ▼
                                         ┌───────────────── PostgreSQL 16 ──────────────────────┐
                                         │ rate tables (structured) │ chunks + pgvector + tsvector │
                                         │ shipments, documents, fields, findings, estimates     │
                                         └───────────────────────────────────────────────────────┘
            Offline:  ingest/ (corpus PDFs → rate tables + chunks + embeddings)
```

### 4.1 Tech stack

| Layer | Choice | Why / notes |
|---|---|---|
| Language | Python 3.11+ | |
| API | **FastAPI** + Pydantic v2 | Typed models shared by extraction, rules and API |
| PDF parsing | **PyMuPDF** (default), **Docling** (tables / complex layout) | Docling is mandatory for Appendix 4R/4RE and Drawback schedule tables |
| Chunking | Custom Python | Section/para-aware (see §5.2) |
| Embeddings | **BAAI/bge-small-en-v1.5** (384-d, CPU) | Query prefix: `"Represent this sentence for searching relevant passages: "`. **Queries only**, not passages |
| Vector store | **PostgreSQL + pgvector** (HNSW, cosine) | |
| Keyword search | **PostgreSQL FTS** (`tsvector`, `english` config) | Plus a `simple`-config column for HS codes / notification numbers |
| Fusion | **Reciprocal Rank Fusion** (k=60) | Optional `bge-reranker-base` on top-20 if time permits |
| LLM | Free-tier API behind an **`LLMClient` adapter** | Primary candidate: Gemini Flash (vision + JSON schema). Fallback: Groq (Llama, text-only). **Check current free-tier quotas before committing** |
| PDF report | WeasyPrint or ReportLab | Cut-line item #2 |
| Packaging | **Docker Compose** (`pgvector/pgvector:pg16`, api) | Local demo; cloud deploy optional |
| Tests | pytest + golden test set (§9) | |

### 4.2 LLM adapter contract

```python
class LLMClient(Protocol):
    def extract(self, schema: type[BaseModel], text: str | None, images: list[bytes] | None) -> ExtractionResult: ...
    def explain(self, question: str, facts: list[Finding | IncentiveLine], context: list[Chunk]) -> Explanation: ...
```

- Provider chosen by env var (`LLM_PROVIDER=gemini|groq|...`). Automatic failover on 429/5xx.
- Temperature 0 for extraction. Responses validated against Pydantic; one repair retry, then fail loudly.
- **Cache** responses keyed by `(provider, model, prompt_hash)` so demo runs never hit rate limits.
- Note for the pitch: free tiers may use inputs for training. Demo uses synthetic documents only; production would use a paid tier with no-training terms.

---

## 5. Data & ingestion

### 5.1 Structured rate tables (source of truth for numbers)

Rates are **never** read out of RAG chunks. They are parsed once from the corpus into tables and spot-checked by hand.

```sql
CREATE TABLE rate_rodtep (
  id SERIAL PRIMARY KEY,
  hs_code VARCHAR(8) NOT NULL,          -- 8-digit ITC-HS tariff line
  appendix TEXT NOT NULL CHECK (appendix IN ('4R','4RE')),
  rate_pct NUMERIC(6,3) NOT NULL,       -- % of FOB
  cap_per_unit NUMERIC(12,2),           -- INR per UQC, NULL if no cap
  uqc TEXT,                             -- unit (KGS, NOS, PCS, ...)
  valid_from DATE NOT NULL,
  valid_to DATE,                        -- NULL = open-ended
  source_doc TEXT NOT NULL,             -- file name in corpus
  source_ref TEXT NOT NULL,             -- notification no. + page/serial
  UNIQUE (hs_code, appendix, valid_from)
);

CREATE TABLE rate_rosctl (...same shape, keyed on hs_code; separate central/state components if notification splits them...);

CREATE TABLE rate_drawback (
  id SERIAL PRIMARY KEY,
  tariff_item TEXT NOT NULL,            -- Drawback Schedule tariff item (e.g. 610901)
  description TEXT,
  uqc TEXT,
  rate_a_pct NUMERIC(6,3), cap_a NUMERIC(12,2),   -- column A: Cenvat/ITC NOT availed
  rate_b_pct NUMERIC(6,3), cap_b NUMERIC(12,2),   -- column B: Cenvat/ITC availed
  valid_from DATE NOT NULL, valid_to DATE,
  source_doc TEXT NOT NULL, source_ref TEXT NOT NULL
);

CREATE TABLE hs_drawback_map (hs_code VARCHAR(8), tariff_item TEXT);  -- many-to-one, built for in-scope chapters
```

**Validity chaining (R6):** Later notifications in the corpus (e.g. Notf. 39, Notf. 15 dt. 30.04.2026, RoDTEP 30.09.2025, Drawback 77/2023 → 33/2024, RoSCTL extensions) set `valid_to` on superseded rows. Lookups always filter `valid_from <= sb_date AND (valid_to IS NULL OR sb_date <= valid_to)`. **No row returned means no rate**, never a guess.

Ingestion scope for 2 days: **full tables for Ch. 50–63, 72, 73, 84, 85**. Other chapters are best effort for the generic fallback.

### 5.2 RAG corpus

```sql
CREATE TABLE chunks (
  id SERIAL PRIMARY KEY,
  source_doc TEXT, scheme TEXT,              -- RoDTEP | RoSCTL | Drawback | FTP | HBP
  section_path TEXT,                         -- e.g. "FTP 2023 > Ch 4 > RoDTEP > Ineligible supplies"
  page_from INT, page_to INT,
  text TEXT NOT NULL,
  embedding VECTOR(384),
  tsv_en TSVECTOR GENERATED ALWAYS AS (to_tsvector('english', text)) STORED,
  tsv_simple TSVECTOR GENERATED ALWAYS AS (to_tsvector('simple', text)) STORED
);
CREATE INDEX ON chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX ON chunks USING gin (tsv_en);
CREATE INDEX ON chunks USING gin (tsv_simple);
```

**Chunking:** split on headings / para numbers first (FTP & HBP paras, notification serials), then pack to roughly 300–500 tokens with about 15% overlap. Never split a table row. Prepend `section_path` to the text before embedding. Rate tables are **not** chunked row-by-row; one summary chunk per table points to the structured table.

**Retrieval:** top-20 vector ∪ top-20 FTS (both configs) → RRF → top-5 (→ optional rerank). Filter by `scheme` when the question is clearly about one scheme.

---

## 6. Core logic

### 6.1 Canonical shipment model

All documents and manual entry normalise into one typed model, with provenance per field:

```python
class FieldValue(BaseModel, Generic[T]):
    value: T | None
    confidence: float              # 0–1
    source: Literal["manual","pdf_text","docling","vision"]
    doc_id: str | None
    page: int | None
    snippet: str | None            # exact source text the value came from
    verified_in_source: bool       # snippet found verbatim in PDF text (digital PDFs)

class LineItem(BaseModel):
    description: FieldValue[str]; hs_code: FieldValue[str]
    quantity: FieldValue[Decimal]; uqc: FieldValue[str]
    unit_price: FieldValue[Decimal]; amount: FieldValue[Decimal]
    net_weight_kg: FieldValue[Decimal]; gross_weight_kg: FieldValue[Decimal]

class Shipment(BaseModel):
    id: str
    exporter: Party   # name, address, IEC, GSTIN, AD code
    consignee: Party
    destination_country: str; mode: Literal["sea","air","road","rail"]
    incoterm: FieldValue[str]; currency: FieldValue[str]
    invoice_value: FieldValue[Decimal]; freight: FieldValue[Decimal]; insurance: FieldValue[Decimal]
    fob_inr: FieldValue[Decimal]           # from SB, or manual
    sb_number: FieldValue[str]; sb_date: FieldValue[date]
    igst_payment: FieldValue[Literal["LUT","IGST_PAID"]]; lut_ref: FieldValue[str]
    schemes_declared: FieldValue[list[str]]  # e.g. RODTEPY, drawback, RoSCTL flags on SB
    authorisations: list[Literal["AA","EPCG","EOU","SEZ","DFIA"]]
    cenvat_itc_availed: bool | None          # drives Drawback column A/B
    is_reexport: bool
    items: list[LineItem]
    per_document: dict[DocType, DocumentFields]   # raw per-doc values kept for mismatch checks
```

### 6.2 Extraction (LLM's job #1)

- One Pydantic schema per document type. The LLM returns JSON for that schema only.
- **Anti-hallucination check:** for digital PDFs, every extracted value's `snippet` must be found (normalised) in the PyMuPDF text. If not, confidence is capped at 0.3 and the field is flagged `unverified` in the UI.
- Fields below 0.6 confidence surface in the UI for **user confirmation/edit** (`PATCH` endpoint). User edits set `source="manual", confidence=1`.
- Deterministic parsing first where trivial: regex for IEC, GSTIN, SB number, dates, HS codes. The LLM fills the rest.

### 6.3 Rules engine (deterministic)

- Pure Python, no I/O except rate-table lookups through a repository interface (so it's unit-testable with fixtures).
- Each rule is a registered function:

```python
@rule(id="MM-QTY-001", area="mismatch", severity="blocker",
      cites=["HBP 2023 ..."])                      # citation keys resolved to chunk ids
def qty_invoice_vs_packing(s: Shipment) -> list[Finding]: ...
```

```python
class Finding(BaseModel):
    rule_id: str
    area: Literal["checklist","mismatch","compliance","eligibility"]
    severity: Literal["blocker","warning","info"]
    title: str                     # templated, not LLM-written
    detail: str                    # templated with actual values
    evidence: list[FieldRef]       # which doc/field/page values were compared
    suggested_fix: str | None
    citations: list[Citation]      # source_doc + ref + chunk_id

class IncentiveLine(BaseModel):
    scheme: Literal["RoDTEP","RoSCTL","Drawback"]
    eligible: bool
    reason_codes: list[str]        # e.g. ["CH61_ROSCTL_EXCLUSIVE"]
    hs_code: str; appendix_or_column: str | None   # "4R" | "4RE" | "A" | "B"
    rate_pct: Decimal | None; cap_per_unit: Decimal | None; uqc: str | None
    fob_inr: Decimal; quantity: Decimal | None
    amount_by_rate: Decimal | None; amount_by_cap: Decimal | None
    amount: Decimal                # min(rate × FOB, cap × qty), or 0
    binding: Literal["rate","cap","none"]
    notification_ref: str; valid_from: date; valid_to: date | None
    trace: list[str]               # human-readable step log
```

- Every evaluation stores `{rule_id, engine_version, inputs_hash, output}` as the **audit trail**.

### 6.4 Rule catalogue (v1)

**Checklist (from shipment setup)**
- `CL-*`: Base 4 documents always required. Add: LUT if IGST not paid; AA/EPCG licence copy if declared; RoSCTL/RoDTEP declaration on SB; BL/AWB and CoO when stretch scope is enabled (CoO marked "required if claiming FTA preference"). Each item carries a one-line reason.

**Mismatch (R8, R9)**
| Rule | Compares | Normalisation |
|---|---|---|
| MM-VAL | Invoice total vs SB invoice value vs PO value | Decimal, 2 dp, same currency only |
| MM-QTY | Per-item and total qty: invoice vs PL vs SB vs PO | Unit aliases (PCS/NOS/Pieces) |
| MM-HS | HS code per item across invoice, PL, SB | Strip dots/spaces; compare 8-digit; 6-digit match + 8-digit diff = blocker with specific message |
| MM-WT | Net/gross weight: PL vs SB (vs invoice if present) | kg; 3 dp |
| MM-CONS | Consignee name + country across all docs | Case, punctuation, legal suffixes (GmbH/Ltd/LLC) |
| MM-INCO | Incoterm on invoice vs PO vs SB | Upper-case; Incoterms 2020 list |
| MM-FOB | If invoice is CIF/CFR: `invoice_value − freight − insurance` = SB FOB (foreign currency) | Same currency only, no FX |

**Compliance (R12)**
- `CMP-IEC`: present, 10 chars, matches across docs.
- `CMP-GSTIN`: present, 15 chars, **checksum valid**, state code consistent, PAN segment consistent with IEC where applicable.
- `CMP-AD`: AD code present on SB.
- `CMP-LUT`: if `igst_payment = LUT`, `lut_ref` present; if neither LUT nor IGST paid → blocker.
- `CMP-CLAIM`: claiming RoDTEP/RoSCTL/Drawback requires the corresponding declaration on the SB. Missing → blocker ("benefit cannot be claimed later if not declared on SB" — verify wording in HBP/circulars).

**Eligibility & amounts (R1–R4, R6)**
1. Resolve `rate_date = sb_date` (manual mode: user-entered expected date, default today).
2. **RoSCTL vs RoDTEP (R2):** HS chapter ∈ {61, 62, 63} and an RoSCTL rate is valid on `rate_date` → RoSCTL eligible, RoDTEP **ineligible** (`CH6x_ROSCTL_EXCLUSIVE`). If RoSCTL has lapsed on that date, fall back to whatever the notification in force says.
3. **RoDTEP exclusions (R1):** re-export, ineligible categories from FTP/HBP → ineligible with reason code. AA/EOU/SEZ → use **Appendix 4RE** if a 4RE row is valid on `rate_date`, otherwise ineligible. EPCG → apply the rule as encoded from the corpus.
4. **Drawback (R4):** map HS → drawback tariff item; pick **column A** if `cenvat_itc_availed = false`, **B** if true, and ask the user if unknown (do not guess). Apply drawback conditions from Notf. 77/2023 as amended (e.g. treatment of AA exports).
5. **Amount (R3):** `amount = min(rate_pct × FOB_INR, cap_per_unit × quantity_in_uqc)`. If the cap exists but quantity is not in the cap's UQC → **don't convert**: return `amount_by_rate` with a warning "cap could not be applied: unit mismatch (KGS vs PCS)".
6. Totals: RoDTEP/RoSCTL + Drawback summed per shipment, each line with its own trace.

> ⚠️ **Rule-encoding checkpoint.** The exact ineligible-category list, AA/EOU/SEZ treatment, RoSCTL validity end date and drawback conditions **must be encoded from the corpus documents, not from memory.** Each rule's `cites` must point to the specific notification/para. T3 + you review this list together on Day 1 afternoon.

### 6.5 Explanation (LLM's job #2)

- Input: the user's question + the relevant `Finding`/`IncentiveLine` objects + top-5 retrieved chunks.
- The LLM **may only** restate facts from those objects and quote or paraphrase chunks. It must cite chunk ids inline (`[c:123]`).
- **Post-checks** (reject + regenerate once, then fall back to the templated explanation):
  - every cited chunk id was in the provided context;
  - **every number in the answer appears in the provided facts** (regex over digits/₹/%).
- If retrieval returns nothing relevant (RRF score below threshold) → "I couldn't find this in the loaded notifications", not a guess.

---

## 7. API contract (backend ⇄ frontend)

Base: `/api/v1`, JSON, errors as `{ "error": { "code": str, "message": str, "details": any } }`. OpenAPI served at `/docs`; **the frontend codes against it**. Pydantic models in §6 are the schema source.

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | DB + LLM provider status |
| POST | `/shipments` | Create from manual setup `{product_desc, hs_code, destination_country, mode, incoterm, fob_inr?, sb_date?, authorisations[], cenvat_itc_availed?, is_reexport}` → `Shipment` |
| GET | `/shipments` | List (CHA view) → `[{id, label, status, blockers, est_total_inr, updated_at}]` |
| GET | `/shipments/{id}` | Full `Shipment` |
| PATCH | `/shipments/{id}` | Edit manual fields |
| GET | `/shipments/{id}/checklist` | `[{doc_type, required: bool, reason, status: "missing"|"uploaded"|"extracted"}]` |
| POST | `/shipments/{id}/documents` | multipart `{file, doc_type}` → `{document_id, status: "processing"}` |
| GET | `/documents/{doc_id}` | `{status, doc_type, pages, fields: {name: FieldValue}, warnings[]}` |
| PATCH | `/documents/{doc_id}/fields` | `{field_path: value}` user corrections |
| GET | `/documents/{doc_id}/file` | Original file (for side-by-side viewer) |
| POST | `/shipments/{id}/evaluate` | Run rules → `{findings: Finding[], incentives: IncentiveLine[], totals: {rodtep, rosctl, drawback, total}, summary: {blockers, warnings}, engine_version, evaluated_at}` |
| GET | `/shipments/{id}/report.pdf` | PDF report (cut-line #2) |
| POST | `/ask` | `{question, shipment_id?}` → `{answer, citations: [{chunk_id, source_doc, section_path, page_from, excerpt}], grounded: bool}` (cut-line #3) |
| GET | `/rates/lookup?hs=61091000&date=2026-12-01` | All scheme rates valid on date, with sources (also powers generic fallback) |

Document processing is synchronous for the demo (small docs). Frontend polls `GET /documents/{id}` until `status ∈ {extracted, failed}`; that keeps the switch to a background worker cheap later.

**UX requirements for the frontend (any framework):**
- Stepper: Setup → Checklist → Upload → Review fields → Results → Ask.
- Results page: blockers first; each finding expandable to evidence (doc + page + snippet) and citation.
- Incentive card: amount, then "how we calculated this" (formula, rate, cap, binding, notification, validity).
- Low-confidence / unverified fields visibly marked and editable.
- Disclaimer footer: "Estimate based on notifications loaded as of <date>. Not legal advice."

---

## 8. Repository layout

```
/
├─ SPEC.md
├─ docker-compose.yml          # postgres(pgvector) + api
├─ .env.example                # LLM_PROVIDER, API keys, DATABASE_URL
├─ data/
│  ├─ corpus/                  # source PDFs (existing)
│  ├─ rates/                   # extracted CSVs (versioned, hand-reviewed) → loaded to DB
│  └─ testset/                 # synthetic shipments + expected outputs (§9)
├─ backend/
│  ├─ app/
│  │  ├─ main.py  api/  models/            # FastAPI routers, Pydantic models
│  │  ├─ extraction/  normalise/           # PyMuPDF/Docling, LLM extraction, span verification
│  │  ├─ rules/                            # registry, catalogue/*.py, engine.py
│  │  ├─ rates/                            # repository (SQL), validity logic
│  │  ├─ retrieval/                        # embed, hybrid search, RRF
│  │  ├─ explain/                          # prompts, post-checks
│  │  ├─ llm/                              # LLMClient + providers + cache
│  │  └─ report/
│  ├─ ingest/                               # corpus → chunks + embeddings; tables → CSV → DB
│  ├─ migrations/
│  └─ tests/                                # unit (rules), integration (API), golden (testset)
└─ frontend/                                # Amar's repo, pulled in (or submodule)
```

---

## 9. Test set & evaluation

**Golden set: 10 synthetic shipments** (5 textile, 5 engineering), each = 4 PDFs (invoice, PL, SB, PO) + `expected.json` (findings by `rule_id`, incentive lines with amounts).

| # | Family | Planted condition(s) |
|---|---|---|
| T1 | Ch 61 T-shirts | Clean. RoSCTL + Drawback A; RoDTEP excluded |
| T2 | Ch 62 shirts | Qty mismatch invoice vs PL; RoSCTL cap binds |
| T3 | Ch 63 bed linen | HS 6-digit same / 8-digit differs between invoice & SB |
| T4 | Ch 52 cotton yarn | RoDTEP 4R (not RoSCTL); Drawback B (ITC availed) |
| T5 | Ch 54 fabric | Re-export → RoDTEP ineligible; missing LUT & IGST |
| E1 | Ch 73 steel fasteners | Clean; RoDTEP cap binds (per-kg) |
| E2 | Ch 84 pump, AA | Appendix 4RE path (or ineligible per date); Drawback AA condition |
| E3 | Ch 85 cables | CIF invoice vs FOB on SB without deduction (MM-FOB) |
| E4 | Ch 72 alloy steel | SB date in an older notification window → older rate applied |
| E5 | Ch 84 valves | Consignee mismatch + invalid GSTIN checksum + missing AD code |

Plus **manual-mode cases** (no PDFs) for checklist and estimate, and **one scanned variant** (T1 as phone photo) for the vision path.

**Metrics reported in the demo/pitch:**
- Mismatch/compliance **recall and precision** on planted issues (target: 100% recall on digital PDFs)
- Incentive **exact-amount match** (target: 10/10)
- Extraction **field accuracy** on core fields (target ≥ 95% digital)
- Retrieval **hit@5** on ~20 hand-written Q→source pairs (target ≥ 85%)

`make eval` runs everything and prints a table; CI-style, rerunnable.

**Unit tests:** every rule has ≥ 1 positive and 1 negative fixture. Rate validity boundaries (day before / on / after a notification date) and cap-vs-rate binding are tested explicitly.

---

## 10. Non-functional

- **Determinism:** same inputs → same findings and amounts (LLM out of the decision path; extraction cached).
- **Traceability:** every number on screen links to a rate-table row (`source_doc`, `source_ref`) and every finding to a `rule_id`.
- **Money:** `Decimal` everywhere, round half-up to ₹1 only at display.
- **Latency targets (demo):** extraction ≤ 15 s/doc, evaluate ≤ 1 s, ask ≤ 8 s.
- **Resilience:** LLM failover + response cache; if extraction fails, the user can still enter fields manually.
- **Privacy:** synthetic data only in the demo; no real exporter documents sent to free-tier APIs.
- **Logging:** structured JSON logs; one request id carried across extract → evaluate → explain.

---

## 11. Two-day plan

| | **You: Backend & Rules** | **Amar: Frontend** | **T3: Corpus, Rates, RAG** | **T4: LLM extraction, Test set, Pitch** |
|---|---|---|---|---|
| **D1 AM** | Repo, Compose, DB migrations, Pydantic models, API skeleton with stubbed responses (§7) | Stepper + screens against stubbed API | Docling on 4R/4RE + Drawback schedule → CSVs for in-scope chapters | `LLMClient` + provider + cache; invoice & PL extraction schemas |
| **D1 PM** | Rules engine core, rate repository with validity, mismatch + compliance rules | Upload, field review/edit UI | Chunker + embeddings + hybrid search + RRF. **Joint rule-encoding review (§6.4 checkpoint)** | SB & PO schemas, span verification; generate test PDFs T1–T5 |
| **D1 end** | ✅ `evaluate` works end-to-end on T1 via manual entry | ✅ Flow clickable on stubs | ✅ Rates loaded, `/rates/lookup` real | ✅ 4 doc types extract on T1 |
| **D2 AM** | Eligibility + amount rules (R1–R4, R6), audit trail, wire extraction → normalise → rules | Results page, incentive "how calculated" card, live API | `/ask` with explain post-checks; retrieval eval set | E1–E5 test PDFs, `expected.json`, `make eval` |
| **D2 PM** | Bug-fix from eval, PDF report | Polish, ask panel, CHA list view | Help with rule fixes, citations wiring | Pitch deck, demo video recording, backup screenshots |
| **D2 end** | **Feature freeze 3 h before submission.** Dry-run the hero flow 3×; record a backup video |

**Cut-line (cut first → last):**
1. Scanned-document vision path
2. PDF report export
3. `/ask` chat → replace with static citations on each finding
4. Engineering-goods depth → generic rate lookup only

**Never cut:** rules engine, mismatch detection, incentive calculation with trace, golden-set eval.

---

## 12. Risks & mitigations

| Risk | Mitigation |
|---|---|
| Rate-table extraction from PDFs is messy | Docling first, hand-fix CSVs for in-scope chapters only; CSVs are committed and reviewed |
| Misencoding a scheme rule (legal nuance) | Every rule cites a corpus para; §6.4 checkpoint; disclaimer in UI |
| Free LLM rate limits mid-demo | Response cache + pre-run demo shipments + failover provider + backup video |
| Notifications in corpus overlap/supersede each other | Explicit `valid_from/valid_to`, boundary tests (E4) |
| Frontend/backend drift | OpenAPI-first; stubs on D1 AM; frontend never invents fields |
| Unit mismatch between cap UQC and invoice units | Don't convert; warn and show the rate-based amount (§6.4 step 5) |

---

## 13. Open items to verify from the corpus (Day 1)

- [ ] Current RoDTEP validity end date and whether Appendix 4RE (AA/EOU/SEZ) is in force on demo SB dates (Notf. 39, Notf. 15 dt. 30.04.2026, 30.09.2025 notification, `41_Notification_2026_27`).
- [ ] RoSCTL validity end date (`Extension30sept26.pdf`, `Extension875GI.pdf`) and its behaviour for SB dates after expiry.
- [ ] Full list of RoDTEP-ineligible supplies/categories (FTP 2023 Ch. 4, HBP 2023).
- [ ] Drawback column A/B definitions and conditions affecting AA / EPCG exports (Notf. 77/2023 as amended by 33/2024; `Drawback_FAQs.pdf`).
- [ ] Relevant date for rate applicability per scheme (SB filing date vs LEO date).
- [ ] Whether benefits must be declared on the SB at filing time (CMP-CLAIM wording).
