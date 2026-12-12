"""Build the canonical Shipment from manual input or a golden-set fixture.

Fixture format: data/testset/README.md. Each document is the base values plus that document's overrides
(per_document). Canonical values come from the shipping bill, the legally relevant document.
Harsh's build_shipment(manual, documents) for extracted PDFs will produce the same shape.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from app.models import DOC_TYPES, DocType, ExtractedField, LineItem, Party, Shipment, ShipmentCreate, manual

from .validators import normalise_hs, parse_decimal

_PARTY = ("exporter.name", "exporter.iec", "exporter.gstin", "consignee.name", "consignee.country")
_ITEM_FIELDS: dict[DocType, tuple[str, ...]] = {
    "invoice": ("description", "hs_code", "quantity", "uqc", "unit_price", "amount"),
    "packing_list": ("description", "hs_code", "quantity", "uqc", "net_weight_kg", "gross_weight_kg"),
    "shipping_bill": ("description", "hs_code", "quantity", "uqc", "fob_inr", "net_weight_kg", "gross_weight_kg"),
    "purchase_order": ("description", "quantity", "uqc", "unit_price", "amount"),
}
_HEADER_FIELDS: dict[DocType, tuple[str, ...]] = {
    "invoice": (*_PARTY, "incoterm", "currency", "invoice_value", "freight", "insurance"),
    "packing_list": ("exporter.name", "consignee.name", "consignee.country"),
    "shipping_bill": (
        *_PARTY, "exporter.ad_code", "incoterm", "currency", "invoice_value", "fob_fc", "fob_inr",
        "sb_number", "sb_date", "igst_payment", "lut_ref", "schemes_declared",
    ),
    "purchase_order": ("consignee.name", "consignee.country", "incoterm", "currency", "invoice_value"),
}  # fmt: skip
_FIXTURE_ITEM_KEYS = {"unit_price": "unit_price_fc", "amount": "amount_fc"}


def _s(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, list):
        return ",".join(value)
    return str(value)


def _total(values: list[Any]) -> Decimal | None:
    """Sum of line values; None if any line lacks the value (a missing value stays missing, never zero)."""
    if any(v in (None, "") for v in values):
        return None
    return sum((Decimal(str(v)) for v in values), Decimal(0))


def _base_values(fx: dict[str, Any]) -> dict[str, str | None]:
    items = fx["items"]
    invoice_value = _total([i.get("amount_fc") for i in items])
    fob_inr = _total([i.get("fob_inr") for i in items])
    freight, insurance = Decimal(fx.get("freight_fc") or "0"), Decimal(fx.get("insurance_fc") or "0")
    fob_fc = None
    if invoice_value is not None:
        fob_fc = invoice_value if fx["incoterm"].upper() == "FOB" else invoice_value - freight - insurance
    base: dict[str, str | None] = {
        "exporter.name": fx["exporter"]["name"],
        "exporter.iec": fx["exporter"].get("iec"),
        "exporter.gstin": fx["exporter"].get("gstin"),
        "exporter.ad_code": fx["exporter"].get("ad_code"),
        "consignee.name": fx["consignee"]["name"],
        "consignee.country": fx["consignee"].get("country"),
        "incoterm": fx["incoterm"],
        "currency": fx["currency"],
        "invoice_value": _s(invoice_value),
        "freight": str(freight),
        "insurance": str(insurance),
        "fob_fc": _s(fob_fc),
        "fob_inr": _s(fob_inr),
        "sb_number": fx.get("sb_number"),
        "sb_date": fx.get("sb_date"),
        "igst_payment": fx.get("igst_payment"),
        "lut_ref": fx.get("lut_ref"),
        "schemes_declared": _s(fx.get("schemes_declared") or []),
    }
    for n, it in enumerate(items):
        for f in {f for fields in _ITEM_FIELDS.values() for f in fields}:
            base[f"items[{n}].{f}"] = _s(it.get(_FIXTURE_ITEM_KEYS.get(f, f)))
    return base


def _per_document(fx: dict[str, Any]) -> dict[DocType, dict[str, ExtractedField[str]]]:
    base = _base_values(fx)
    out: dict[DocType, dict[str, ExtractedField[str]]] = {}
    overrides = fx.get("per_document", {})
    for doc in DOC_TYPES:
        paths = list(_HEADER_FIELDS[doc])
        for n in range(len(fx["items"])):
            paths += [f"items[{n}].{f}" for f in _ITEM_FIELDS[doc]]
        values = {p: base.get(p) for p in paths}
        values.update(overrides.get(doc, {}))
        out[doc] = {p: manual(v) for p, v in values.items()}
    return out


def _dec_field(value: str | None) -> ExtractedField:
    return manual(parse_decimal(value))


def shipment_from_fixture(fx: dict[str, Any], shipment_id: str | None = None) -> Shipment:
    per_doc = _per_document(fx)
    sb = {p: f.value for p, f in per_doc["shipping_bill"].items()}
    exporter = fx["exporter"]
    items = []
    for n, it in enumerate(fx["items"]):
        items.append(
            LineItem(
                line_no=n,
                description=manual(sb.get(f"items[{n}].description")),
                hs_code=manual(normalise_hs(sb.get(f"items[{n}].hs_code"))),
                quantity=_dec_field(sb.get(f"items[{n}].quantity")),
                uqc=manual(sb.get(f"items[{n}].uqc")),
                unit_price=_dec_field(it.get("unit_price_fc")),
                amount=_dec_field(it.get("amount_fc")),
                fob_inr=_dec_field(sb.get(f"items[{n}].fob_inr")),
                net_weight_kg=_dec_field(sb.get(f"items[{n}].net_weight_kg")),
                gross_weight_kg=_dec_field(sb.get(f"items[{n}].gross_weight_kg")),
                fibre=manual(it.get("fibre")),
            )
        )
    return Shipment(
        id=shipment_id or fx["case_id"],
        label=fx.get("label") or fx["case_id"],
        mode_of_input="documents",
        exporter=Party(
            name=manual(sb.get("exporter.name")),
            address=manual(exporter.get("address")),
            iec=manual(sb.get("exporter.iec")),
            gstin=manual(sb.get("exporter.gstin")),
            ad_code=manual(sb.get("exporter.ad_code")),
        ),
        consignee=Party(
            name=manual(sb.get("consignee.name")),
            address=manual(fx["consignee"].get("address")),
            country=manual(sb.get("consignee.country")),
        ),
        destination_country=fx.get("destination_country"),
        transport_mode=fx.get("transport_mode"),
        incoterm=manual(sb.get("incoterm")),
        currency=manual(sb.get("currency")),
        invoice_value=_dec_field(sb.get("invoice_value")),
        freight=_dec_field(fx.get("freight_fc")),
        insurance=_dec_field(fx.get("insurance_fc")),
        fob_inr=_dec_field(sb.get("fob_inr")),
        sb_number=manual(sb.get("sb_number")),
        sb_date=manual(sb.get("sb_date")),
        igst_payment=manual(sb.get("igst_payment")),
        lut_ref=manual(sb.get("lut_ref")),
        schemes_declared=manual(list(fx.get("schemes_declared") or [])),
        authorisations=list(fx.get("authorisations") or []),
        cenvat_itc_availed=fx.get("cenvat_itc_availed"),
        is_reexport=bool(fx.get("is_reexport")),
        items=items,
        per_document=per_doc,
    )


def shipment_from_manual(req: ShipmentCreate, shipment_id: str | None = None) -> Shipment:
    """Manual setup: one line, no documents yet (so no cross-document checks)."""
    sid = shipment_id or uuid.uuid4().hex[:12]
    return Shipment(
        id=sid,
        label=req.label or req.product_desc,
        mode_of_input="manual",
        destination_country=req.destination_country.upper(),
        transport_mode=req.mode,
        consignee=Party(country=manual(req.destination_country.upper())),
        incoterm=manual(req.incoterm.upper()),
        fob_inr=manual(req.fob_inr),
        sb_date=manual(req.sb_date),
        igst_payment=manual(req.igst_payment),
        lut_ref=manual(req.lut_ref),
        schemes_declared=manual(list(req.schemes_declared)),
        authorisations=list(req.authorisations),
        cenvat_itc_availed=req.cenvat_itc_availed,
        is_reexport=req.is_reexport,
        items=[
            LineItem(
                line_no=0,
                description=manual(req.product_desc),
                hs_code=manual(normalise_hs(req.hs_code)),
                quantity=manual(req.quantity),
                uqc=manual(req.uqc),
                fob_inr=manual(req.fob_inr),
                fibre=manual(req.fibre),
            )
        ],
    )
