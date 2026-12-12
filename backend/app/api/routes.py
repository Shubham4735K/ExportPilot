"""REST API v1 (SPEC §7). Response bodies are the shared models in app.models."""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.config import VALIDITY_HORIZON, get_settings
from app.explain import ExplainLLMClient, Explanation, explain
from app.extraction import extract
from app.llm import LLMClient
from app.models import (
    ChecklistItem,
    DocType,
    Document,
    EvaluationResult,
    Provenance,
    Scheme,
    Shipment,
    ShipmentCreate,
    ShipmentPatch,
    ShipmentSummary,
    manual,
)
from app.normalise.build import build_shipment, shipment_from_fixture, shipment_from_manual
from app.normalise.validators import is_hs8, normalise_hs
from app.rates import CsvRateRepository
from app.retrieval import Retriever
from app.rules.catalogue import checklist
from app.rules.engine import evaluate
from app.rules.registry import all_rules, engine_version

from .deps import get_extraction_client, get_llm_client, get_rates, get_retriever, get_store, today
from .errors import ERROR_RESPONSES, UPLOAD_ERROR_RESPONSES, ApiError
from .store import Store

router = APIRouter(prefix="/api/v1", responses=ERROR_RESPONSES)

MAX_UPLOAD_BYTES = 20 * 1024 * 1024  # shipping documents are a few pages; refuse anything far larger
MAX_QUESTION_CHARS = 2000
# ShipmentPatch fields whose Shipment counterpart cannot be None (null would otherwise surface as a 500).
_NON_NULLABLE_PATCH = frozenset({"label", "authorisations", "is_reexport"})

StoreDep = Annotated[Store, Depends(get_store)]
RatesDep = Annotated[CsvRateRepository, Depends(get_rates)]
RetrieverDep = Annotated[Retriever, Depends(get_retriever)]
ExplainLLMDep = Annotated[ExplainLLMClient | None, Depends(get_llm_client)]
ExtractLLMDep = Annotated[LLMClient, Depends(get_extraction_client)]


def _record(store: Store, shipment_id: str):
    rec = store.get(shipment_id)
    if rec is None:
        raise ApiError(404, "NOT_FOUND", f"shipment {shipment_id} not found")
    return rec


# ---------------------------------------------------------------------------------------------- health
class Health(BaseModel):
    status: Literal["ok"]
    engine_version: str
    rules: int
    rate_store: Literal["csv", "postgres"]
    database: Literal["not configured", "configured (unused in v1)"]
    llm_provider: str
    validity_horizon: date


@router.get("/health", response_model=Health, tags=["meta"])
def health(rates: RatesDep) -> Health:
    s = get_settings()
    return Health(status="ok", engine_version=engine_version(), rules=len(all_rules()), rate_store="csv",
                  database="configured (unused in v1)" if s.database_url else "not configured",
                  llm_provider=s.llm_provider, validity_horizon=VALIDITY_HORIZON)  # fmt: skip


class RuleOut(BaseModel):
    id: str
    area: str
    severity: str
    title: str
    version: str
    provenance: Provenance
    citations: list[dict]


@router.get("/rules", response_model=list[RuleOut], tags=["meta"])
def rules() -> list[RuleOut]:
    return [RuleOut(id=r.meta.id, area=r.meta.area, severity=r.meta.severity, title=r.meta.title,
                    version=r.meta.version, provenance=r.meta.provenance,
                    citations=[c.model_dump() for c in r.citations]) for r in all_rules()]  # fmt: skip


# ---------------------------------------------------------------------------------------------- shipments
@router.post("/shipments", response_model=Shipment, status_code=201, tags=["shipments"])
def create_shipment(req: ShipmentCreate, store: StoreDep) -> Shipment:
    return store.put(shipment_from_manual(req)).shipment


@router.get("/shipments", response_model=list[ShipmentSummary], tags=["shipments"])
def list_shipments(store: StoreDep) -> list[ShipmentSummary]:
    out = []
    for rec in store.all():
        ev = rec.evaluation
        out.append(ShipmentSummary(id=rec.shipment.id, label=rec.shipment.label,
                                   status="evaluated" if ev else "new",
                                   blockers=ev.summary["blockers"] if ev else 0,
                                   est_total_inr=ev.totals.total if ev else None,
                                   updated_at=rec.updated_at.isoformat()))  # fmt: skip
    return out


@router.get("/shipments/{shipment_id}", response_model=Shipment, tags=["shipments"])
def get_shipment(shipment_id: str, store: StoreDep) -> Shipment:
    return _record(store, shipment_id).shipment


@router.patch("/shipments/{shipment_id}", response_model=Shipment, tags=["shipments"])
def patch_shipment(shipment_id: str, patch: ShipmentPatch, store: StoreDep) -> Shipment:
    s = _record(store, shipment_id).shipment.model_copy(deep=True)
    changes = patch.model_dump(exclude_unset=True)
    null_required = sorted(n for n in _NON_NULLABLE_PATCH if n in changes and changes[n] is None)
    if null_required:
        raise ApiError(422, "VALIDATION", f"field(s) cannot be null: {', '.join(null_required)}")
    if "label" in changes:
        s.label = changes["label"]
    for name in ("sb_date", "igst_payment", "lut_ref", "schemes_declared"):
        if name in changes:
            setattr(s, name, manual(changes[name]))
    if "fob_inr" in changes:
        s.fob_inr = manual(changes["fob_inr"])
        if len(s.items) == 1:
            s.items[0].fob_inr = manual(changes["fob_inr"])
    for name in ("quantity", "uqc"):
        if name in changes and s.items:
            setattr(s.items[0], name, manual(changes[name]))
    for name in ("authorisations", "cenvat_itc_availed", "is_reexport"):
        if name in changes:
            setattr(s, name, changes[name])
    return store.put(Shipment.model_validate(s.model_dump())).shipment


@router.get("/shipments/{shipment_id}/checklist", response_model=list[ChecklistItem], tags=["shipments"])
def get_checklist(shipment_id: str, store: StoreDep) -> list[ChecklistItem]:
    rec = _record(store, shipment_id)
    status = {d.doc_type: ("extracted" if d.status == "extracted" else "uploaded") for d in rec.documents.values()}
    return checklist(rec.shipment, status)


@router.post("/shipments/{shipment_id}/evaluate", response_model=EvaluationResult, tags=["evaluation"])
def evaluate_shipment(shipment_id: str, store: StoreDep, rates: RatesDep) -> EvaluationResult:
    rec = _record(store, shipment_id)
    result = evaluate(rec.shipment, rates, today=today())
    store.save_evaluation(shipment_id, result)
    return result


@router.get("/shipments/{shipment_id}/report.pdf", tags=["evaluation"])
def report(shipment_id: str, store: StoreDep) -> None:
    _record(store, shipment_id)
    raise ApiError(501, "NOT_IMPLEMENTED", "PDF report is not built yet (PLAN task A4)")


# ---------------------------------------------------------------------------------------------- documents
class DocumentAccepted(BaseModel):
    document_id: str
    status: Literal["processing", "extracted", "failed"]


_SAFE = re.compile(r"[^A-Za-z0-9._-]")


def _rebuild_from_docs(store: Store, shipment_id: str) -> None:
    rec = store.get(shipment_id)
    if rec is None:
        return
    active = [d for d in rec.documents.values() if d.status == "extracted" or d.fields]
    if active:
        store.put(build_shipment(rec.shipment, active, shipment_id=shipment_id))


@router.post("/shipments/{shipment_id}/documents", response_model=DocumentAccepted, status_code=202,
             tags=["documents"], responses=UPLOAD_ERROR_RESPONSES)  # fmt: skip
async def upload_document(
    shipment_id: str,
    store: StoreDep,
    llm_client: ExtractLLMDep,
    file: Annotated[UploadFile, File()],
    doc_type: Annotated[DocType, Form()],
) -> DocumentAccepted:
    _record(store, shipment_id)
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if not data:
        raise ApiError(422, "VALIDATION", "empty file")
    if len(data) > MAX_UPLOAD_BYTES:
        raise ApiError(413, "TOO_LARGE", f"file exceeds {MAX_UPLOAD_BYTES // (1024 * 1024)} MiB")
    doc_id = uuid.uuid4().hex[:12]
    folder = get_settings().uploads_dir / shipment_id
    folder.mkdir(parents=True, exist_ok=True)
    name = _SAFE.sub("_", file.filename or f"{doc_type}.pdf")
    (folder / f"{doc_id}_{name}").write_bytes(data)
    try:
        # extract() is synchronous (PDF parsing, OCR subprocess, blocking LLM HTTP): keep it off the event loop.
        doc = await run_in_threadpool(
            extract, data, doc_type, doc_id, client=llm_client, filename=name, shipment_id=shipment_id
        )
    except Exception as exc:
        doc = Document(id=doc_id, shipment_id=shipment_id, doc_type=doc_type, filename=name,
                       sha256=hashlib.sha256(data).hexdigest(), status="failed",
                       warnings=[f"Extraction failed ({type(exc).__name__}); enter the fields manually."],
                       uploaded_at=datetime.now(UTC))  # fmt: skip
    store.add_document(doc)
    if doc.status == "extracted":
        _rebuild_from_docs(store, shipment_id)
    return DocumentAccepted(document_id=doc_id, status=doc.status)


def _doc(store: Store, doc_id: str) -> Document:
    doc = store.document(doc_id)
    if doc is None:
        raise ApiError(404, "NOT_FOUND", f"document {doc_id} not found")
    return doc


@router.get("/documents/{doc_id}", response_model=Document, tags=["documents"])
def get_document(doc_id: str, store: StoreDep) -> Document:
    return _doc(store, doc_id)


@router.patch("/documents/{doc_id}/fields", response_model=Document, tags=["documents"])
def patch_document_fields(doc_id: str, edits: dict[str, str | None], store: StoreDep) -> Document:
    doc = _doc(store, doc_id)
    for path, value in edits.items():
        f = manual(value)
        f.user_edited = True
        doc.fields[path] = f
    store.add_document(doc)
    _rebuild_from_docs(store, doc.shipment_id)
    return doc


@router.get("/documents/{doc_id}/file", tags=["documents"])
def get_document_file(doc_id: str, store: StoreDep) -> FileResponse:
    doc = _doc(store, doc_id)
    path = get_settings().uploads_dir / doc.shipment_id / f"{doc.id}_{doc.filename}"
    if not path.exists():
        raise ApiError(404, "NOT_FOUND", "original file no longer available")
    return FileResponse(path, filename=doc.filename)


# ---------------------------------------------------------------------------------------------- ask
class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=MAX_QUESTION_CHARS)
    shipment_id: str | None = None


_SCHEME_PATTERNS: tuple[tuple[Scheme, re.Pattern[str]], ...] = (
    ("RoDTEP", re.compile(r"\brodtep\b", re.IGNORECASE)),
    ("RoSCTL", re.compile(r"\brosctl\b", re.IGNORECASE)),
    ("Drawback", re.compile(r"\bdrawback\b", re.IGNORECASE)),
)


def _detect_scheme(question: str) -> Scheme | None:
    hits = [scheme for scheme, pat in _SCHEME_PATTERNS if pat.search(question)]
    return hits[0] if len(hits) == 1 else None


def _retrieval_params(question: str, facts: EvaluationResult | None) -> tuple[str, Scheme | None]:
    """Focus retrieval using the shipment's fired reasons/traces without altering the user question."""
    scheme = _detect_scheme(question)
    if facts is None:
        return question, scheme

    extra: list[str] = []
    relevant_inc = [
        inc for inc in facts.incentives if inc.status != "eligible" and (scheme is None or inc.scheme == scheme)
    ]
    for inc in relevant_inc[:2]:
        if inc.trace:
            extra.append(inc.trace[0])
        if inc.citations:
            extra.append(inc.citations[0].quote[:120])
        if "ROSCTL_EXCLUSIVE" in inc.reason_codes:
            scheme = None  # exclusivity rules live in RoSCTL notifications
    for f in facts.findings[:2]:
        if f.severity == "blocker":
            extra.append(f.title)

    query = f"{question} {' '.join(extra)}".strip() if extra else question
    return query, scheme


@router.post("/ask", response_model=Explanation, tags=["ask"])
def ask(
    req: AskRequest,
    store: StoreDep,
    rates: RatesDep,
    retriever: RetrieverDep,
    llm_client: ExplainLLMDep,
) -> Explanation:
    facts: EvaluationResult | None = None
    if req.shipment_id is not None:
        rec = _record(store, req.shipment_id)
        facts = rec.evaluation
        if facts is None:
            facts = evaluate(rec.shipment, rates, today=today())
            store.save_evaluation(req.shipment_id, facts)
    query, scheme = _retrieval_params(req.question, facts)
    chunks = retriever.search(query, scheme=scheme, k=5)
    return explain(req.question, facts, chunks, llm_client=llm_client)


# ---------------------------------------------------------------------------------------------- rates
class RateOut(BaseModel):
    row_id: str
    scheme: Scheme
    key: str
    basis: str | None
    description: str
    uqc: str | None
    rate_pct: Decimal
    cap_per_unit: Decimal | None
    provenance: Provenance


class WindowOut(BaseModel):
    window_id: str
    provenance: Provenance


class RatesLookup(BaseModel):
    hs_code: str
    date: date
    after_horizon: bool
    windows: dict[str, WindowOut | None]
    air_items: dict[str, str | None]
    rates: list[RateOut]


@router.get("/rates/lookup", response_model=RatesLookup, tags=["rates"])
def rates_lookup(rates: RatesDep, hs: Annotated[str, Query(description="8-digit ITC-HS")],
                 on: Annotated[date, Query(alias="date")]) -> RatesLookup:  # fmt: skip
    code = normalise_hs(hs) or ""
    if not is_hs8(code):
        raise ApiError(422, "VALIDATION", "hs must be an 8-digit ITC-HS code")
    windows = {}
    for scheme in ("RoDTEP", "RoSCTL", "Drawback"):
        w = rates.window(scheme, on)
        windows[scheme] = WindowOut(window_id=w.window_id, provenance=w.provenance) if w else None
    air = {t: (m.air_item if (m := rates.air_item(code, t, on)) else None) for t in ("rosctl", "drawback")}
    rows = [RateOut(row_id=r.row_id, scheme=r.scheme, key=r.key, basis=r.basis, description=r.description,
                    uqc=r.uqc, rate_pct=r.rate_pct, cap_per_unit=r.cap_per_unit, provenance=r.provenance)
            for r in rates.all_for_hs(code, on)]  # fmt: skip
    return RatesLookup(hs_code=code, date=on, after_horizon=on > VALIDITY_HORIZON, windows=windows,
                       air_items=air, rates=rows)  # fmt: skip


# ---------------------------------------------------------------------------------------------- demo
@router.post("/demo/testset/{case_id}", response_model=Shipment, status_code=201, tags=["demo"])
def load_testset_case(case_id: str, store: StoreDep) -> Shipment:
    """Load a golden case (data/testset/<case_id>) as a document-based shipment, for demos and UI work."""
    if not re.fullmatch(r"[A-Z]\d{1,2}", case_id):
        raise ApiError(422, "VALIDATION", "case_id looks like T1 or E3")
    path = get_settings().testset_dir / case_id / "shipment.json"
    if not path.exists():
        raise ApiError(404, "NOT_FOUND", f"no golden case {case_id}")
    fx = json.loads(path.read_text(encoding="utf-8"))
    return store.put(shipment_from_fixture(fx, shipment_id=f"demo-{case_id.lower()}")).shipment
