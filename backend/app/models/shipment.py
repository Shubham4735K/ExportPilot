"""Canonical shipment model. Documents and manual entry both normalise into this, with provenance per field."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Generic, Literal, TypeVar

from pydantic import Field

from .common import Authorisation, Dec, DocType, Scheme, StrictModel

T = TypeVar("T")

FieldSource = Literal["manual", "pdf_text", "docling", "ocr", "vision"]


class ExtractedField(StrictModel, Generic[T]):
    value: T | None = None
    raw_text: str | None = None
    confidence: float = Field(default=1.0, ge=0, le=1)  # a probability, not money
    source: FieldSource = "manual"
    doc_id: str | None = None
    page: int | None = None
    snippet: str | None = None
    verified_in_source: bool = False
    user_edited: bool = False


def manual(value: T | None) -> ExtractedField[T]:
    """A user-entered value: confidence 1, source manual."""
    return ExtractedField(value=value, source="manual", confidence=1.0)


class Party(StrictModel):
    name: ExtractedField[str] = Field(default_factory=ExtractedField)
    address: ExtractedField[str] = Field(default_factory=ExtractedField)
    country: ExtractedField[str] = Field(default_factory=ExtractedField)
    iec: ExtractedField[str] = Field(default_factory=ExtractedField)
    gstin: ExtractedField[str] = Field(default_factory=ExtractedField)
    ad_code: ExtractedField[str] = Field(default_factory=ExtractedField)


class LineItem(StrictModel):
    line_no: int = Field(ge=0)
    description: ExtractedField[str] = Field(default_factory=ExtractedField)
    hs_code: ExtractedField[str] = Field(default_factory=ExtractedField)
    quantity: ExtractedField[Dec] = Field(default_factory=ExtractedField)
    uqc: ExtractedField[str] = Field(default_factory=ExtractedField)
    unit_price: ExtractedField[Dec] = Field(default_factory=ExtractedField)
    amount: ExtractedField[Dec] = Field(default_factory=ExtractedField)
    fob_inr: ExtractedField[Dec] = Field(default_factory=ExtractedField)
    net_weight_kg: ExtractedField[Dec] = Field(default_factory=ExtractedField)
    gross_weight_kg: ExtractedField[Dec] = Field(default_factory=ExtractedField)
    fibre: ExtractedField[str] = Field(default_factory=ExtractedField)  # drives HS -> AIR item for textiles


class Shipment(StrictModel):
    id: str
    label: str
    mode_of_input: Literal["manual", "documents"] = "manual"
    exporter: Party = Field(default_factory=Party)
    consignee: Party = Field(default_factory=Party)
    destination_country: str | None = None
    transport_mode: Literal["sea", "air", "road", "rail"] | None = None
    incoterm: ExtractedField[str] = Field(default_factory=ExtractedField)
    currency: ExtractedField[str] = Field(default_factory=ExtractedField)
    invoice_value: ExtractedField[Dec] = Field(default_factory=ExtractedField)
    freight: ExtractedField[Dec] = Field(default_factory=ExtractedField)
    insurance: ExtractedField[Dec] = Field(default_factory=ExtractedField)
    fob_inr: ExtractedField[Dec] = Field(default_factory=ExtractedField)
    sb_number: ExtractedField[str] = Field(default_factory=ExtractedField)
    sb_date: ExtractedField[date] = Field(default_factory=ExtractedField)
    igst_payment: ExtractedField[Literal["LUT", "IGST_PAID"]] = Field(default_factory=ExtractedField)
    lut_ref: ExtractedField[str] = Field(default_factory=ExtractedField)
    schemes_declared: ExtractedField[list[Scheme]] = Field(default_factory=ExtractedField)
    authorisations: list[Authorisation] = Field(default_factory=list)
    cenvat_itc_availed: bool | None = None  # informational: 77/2023 has a single drawback column
    is_reexport: bool = False
    items: list[LineItem] = Field(default_factory=list)
    # Raw per-document values (dotted paths, e.g. "items[0].quantity") kept for cross-document checks.
    per_document: dict[DocType, dict[str, ExtractedField[str]]] = Field(default_factory=dict)


class ShipmentCreate(StrictModel):
    """Manual setup (SPEC §7 POST /shipments): one line item, before any document exists."""

    label: str | None = None
    product_desc: str
    hs_code: str = Field(pattern=r"^\d{4}\.?\d{2}\.?\d{2}$")
    destination_country: str = Field(min_length=2, max_length=2, description="ISO 3166-1 alpha-2")
    mode: Literal["sea", "air", "road", "rail"]
    incoterm: str
    fob_inr: Dec | None = None
    quantity: Dec | None = None
    uqc: str | None = None
    sb_date: date | None = None
    authorisations: list[Authorisation] = Field(default_factory=list)
    cenvat_itc_availed: bool | None = None
    is_reexport: bool = False
    igst_payment: Literal["LUT", "IGST_PAID"] | None = None
    lut_ref: str | None = None
    schemes_declared: list[Scheme] = Field(default_factory=list)
    fibre: str | None = None


class ShipmentPatch(StrictModel):
    """Editable manual fields; omitted fields are unchanged."""

    label: str | None = None
    fob_inr: Dec | None = None
    quantity: Dec | None = None
    uqc: str | None = None
    sb_date: date | None = None
    authorisations: list[Authorisation] | None = None
    cenvat_itc_availed: bool | None = None
    is_reexport: bool | None = None
    igst_payment: Literal["LUT", "IGST_PAID"] | None = None
    lut_ref: str | None = None
    schemes_declared: list[Scheme] | None = None


class ShipmentSummary(StrictModel):
    id: str
    label: str
    status: Literal["new", "evaluated"]
    blockers: int
    est_total_inr: Decimal | None
    updated_at: str


ZERO = Decimal("0")
