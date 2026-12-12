"""Per-document extraction schemas (H4).

One spec per document type: `key -> label as it usually appears in the document`. Keys are dotted paths that match
`Shipment.per_document` (e.g. "exporter.name", "items[0].quantity"). The LLM fills `value` + a verbatim `snippet`;
the code verifies the snippet against the PDF text (span.py). The LLM never normalises, converts or computes.
"""

from __future__ import annotations

from dataclasses import dataclass

from pydantic import BaseModel, Field, create_model

from app.models import DocType


class FieldOut(BaseModel):
    value: str | None = Field(default=None, description="Text exactly as written in the document; null if absent")
    snippet: str | None = Field(default=None, description="The exact line from the document that contains the value")
    confidence: float = Field(default=0.8, ge=0, le=1)


@dataclass(frozen=True)
class DocSpec:
    doc_type: DocType
    title: str
    header: dict[str, str]  # key -> usual label
    item: dict[str, str]
    model: type[BaseModel]

    def attr(self, key: str) -> str:
        return key.replace(".", "_")


_PARTY = {
    "exporter.name": "Exporter Name",
    "exporter.address": "Exporter Address",
    "consignee.name": "Consignee Name",
    "consignee.country": "Consignee Country",
    "consignee.address": "Consignee Address",
}

_RAW: dict[DocType, tuple[str, dict[str, str], dict[str, str]]] = {
    "invoice": (
        "COMMERCIAL INVOICE",
        {
            **_PARTY,
            "exporter.iec": "Exporter IEC",
            "exporter.gstin": "Exporter GSTIN",
            "incoterm": "Incoterm",
            "currency": "Currency",
            "invoice_value": "Invoice Value",
            "freight": "Freight",
            "insurance": "Insurance",
            "destination_country": "Destination Country",
        },
        {
            "description": "Description",
            "hs_code": "HS Code",
            "quantity": "Quantity",
            "uqc": "UQC",
            "unit_price": "Unit Price",
            "amount": "Amount",
        },
    ),
    "packing_list": (
        "PACKING LIST",
        {
            "exporter.name": "Exporter Name",
            "exporter.address": "Exporter Address",
            "consignee.name": "Consignee Name",
            "consignee.country": "Consignee Country",
            "consignee.address": "Consignee Address",
            "destination_country": "Destination Country",
        },
        {
            "description": "Description",
            "hs_code": "HS Code",
            "quantity": "Quantity",
            "uqc": "UQC",
            "net_weight_kg": "Net Weight KG",
            "gross_weight_kg": "Gross Weight KG",
        },
    ),
    "shipping_bill": (
        "SHIPPING BILL",
        {
            "sb_number": "SB Number",
            "sb_date": "SB Date",
            **_PARTY,
            "exporter.iec": "Exporter IEC",
            "exporter.gstin": "Exporter GSTIN",
            "exporter.ad_code": "Exporter AD Code",
            "incoterm": "Incoterm",
            "currency": "Currency",
            "invoice_value": "Invoice Value",
            "fob_fc": "FOB FC",
            "fob_inr": "FOB INR",
            "igst_payment": "IGST Payment",
            "lut_ref": "LUT Ref",
            "schemes_declared": "Schemes Declared",
            "destination_country": "Destination Country",
        },
        {
            "description": "Description",
            "hs_code": "HS Code",
            "quantity": "Quantity",
            "uqc": "UQC",
            "fob_inr": "FOB INR",
            "net_weight_kg": "Net Weight KG",
            "gross_weight_kg": "Gross Weight KG",
        },
    ),
    "purchase_order": (
        "PURCHASE ORDER",
        {
            "exporter.address": "Exporter Address",
            "consignee.name": "Consignee Name",
            "consignee.country": "Consignee Country",
            "consignee.address": "Consignee Address",
            "incoterm": "Incoterm",
            "currency": "Currency",
            "invoice_value": "Invoice Value",
            "destination_country": "Destination Country",
        },
        {
            "description": "Description",
            "quantity": "Quantity",
            "uqc": "UQC",
            "unit_price": "Unit Price",
            "amount": "Amount",
        },
    ),
}


def _group(name: str, keys: dict[str, str]) -> type[BaseModel]:
    fields = {k.replace(".", "_"): (FieldOut, Field(default_factory=FieldOut)) for k in keys}
    return create_model(name, **fields)  # type: ignore[call-overload]


def _build(doc_type: DocType) -> DocSpec:
    title, header, item = _RAW[doc_type]
    base = "".join(p.title() for p in doc_type.split("_"))
    header_model = _group(f"{base}Header", header)
    item_model = _group(f"{base}Item", item)
    model = create_model(
        f"{base}Extraction",
        header=(header_model, Field(default_factory=header_model)),
        items=(list[item_model], Field(default_factory=list)),  # type: ignore[valid-type]
    )
    return DocSpec(doc_type, title, header, item, model)


SPECS: dict[DocType, DocSpec] = {d: _build(d) for d in _RAW}
