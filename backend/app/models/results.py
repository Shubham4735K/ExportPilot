"""Engine output: findings, incentive lines, checklist, evaluation result, documents and rules."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import Field

from .common import Citation, DocType, Provenance, Scheme, Severity, StrictModel
from .shipment import ExtractedField

IncentiveStatus = Literal["eligible", "ineligible", "validity must be confirmed", "no rate found", "needs input"]
RuleArea = Literal["checklist", "mismatch", "compliance", "eligibility", "amount"]


class Rule(StrictModel):
    id: str
    area: RuleArea
    severity: Severity
    title: str
    applies_to: list[Scheme] | None = None
    hs_chapters: list[str] | None = None
    cites: list[str] = Field(default_factory=list)
    provenance: Provenance
    version: str


class FieldRef(StrictModel):
    doc_type: DocType | Literal["manual"]
    field_path: str
    value: str | None
    page: int | None = None
    snippet: str | None = None


class ValidationFinding(StrictModel):
    rule_id: str
    rule_version: str
    area: Literal["checklist", "mismatch", "compliance", "eligibility"]
    severity: Severity
    title: str
    detail: str
    line_no: int | None = None
    evidence: list[FieldRef] = Field(default_factory=list)
    suggested_fix: str | None = None
    citations: list[Citation] = Field(default_factory=list)


class IncentiveComponent(StrictModel):
    """One rate row applied to one line (RoSCTL has a state and a central component)."""

    name: str  # "rate" | "state" | "central"
    rate_row_id: str
    rate_pct: Decimal
    cap_per_unit: Decimal | None
    uqc: str | None
    amount_by_rate: Decimal
    amount_by_cap: Decimal | None
    amount: Decimal | None
    binding: Literal["rate", "cap", "none"]
    provenance: Provenance


class IncentiveResult(StrictModel):
    scheme: Scheme
    line_no: int
    hs_code: str | None
    status: IncentiveStatus
    reason_codes: list[str] = Field(default_factory=list)
    basis: Literal["4R", "4RE"] | None = None
    fob_inr: Decimal | None = None
    quantity: Decimal | None = None
    components: list[IncentiveComponent] = Field(default_factory=list)
    amount_by_rate: Decimal | None = None
    amount_by_cap: Decimal | None = None
    amount: Decimal | None = None  # None unless status == "eligible"
    binding: Literal["rate", "cap", "none", "per component"] = "none"
    validity_window: str | None = None
    citations: list[Citation] = Field(default_factory=list)
    trace: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ChecklistItem(StrictModel):
    doc_type: str
    required: bool
    reason: str
    status: Literal["missing", "uploaded", "extracted", "not uploadable"] = "missing"
    citations: list[Citation] = Field(min_length=1)


class Totals(StrictModel):
    RoDTEP: Decimal
    RoSCTL: Decimal
    Drawback: Decimal
    total: Decimal


class EvaluationResult(StrictModel):
    shipment_id: str
    findings: list[ValidationFinding]
    incentives: list[IncentiveResult]
    totals: Totals
    totals_partial: bool
    summary: dict[Literal["blockers", "warnings"], int]
    engine_version: str
    inputs_hash: str
    rate_date: date | None
    evaluated_at: datetime


class Document(StrictModel):
    id: str
    shipment_id: str
    doc_type: DocType
    filename: str
    sha256: str
    pages: int | None = None
    input_mode: Literal["pdf_text", "ocr", "vision"] = "pdf_text"
    status: Literal["processing", "extracted", "failed"]
    fields: dict[str, ExtractedField] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    uploaded_at: datetime
