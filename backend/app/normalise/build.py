"""Build the canonical Shipment from manual input or a golden-set fixture.

Fixture format: data/testset/README.md. Each document is the base values plus that document's overrides
(per_document). Canonical values come from the shipping bill, the legally relevant document.
Harsh's build_shipment(manual, documents) for extracted PDFs will produce the same shape.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable, Sequence
from datetime import date
from decimal import Decimal
from typing import Any, TypeVar

from app.models import (
    DOC_TYPES,
    SCHEMES,
    DocType,
    Document,
    ExtractedField,
    LineItem,
    Party,
    Scheme,
    Shipment,
    ShipmentCreate,
)
from app.models import manual as manual_field

from .normalisers import normalise_currency, normalise_incoterm, parse_date
from .normalisers import normalise_hs as strict_normalise_hs
from .normalisers import parse_decimal as strict_parse_decimal
from .validators import normalise_code, normalise_hs, normalise_uqc, parse_decimal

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
    # str() first: a JSON number would otherwise reach Decimal as a binary float (CLAUDE.md rule 3)
    freight = Decimal(str(fx.get("freight_fc") or "0"))
    insurance = Decimal(str(fx.get("insurance_fc") or "0"))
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
        out[doc] = {p: manual_field(v) for p, v in values.items()}
    return out


def _dec_field(value: str | None) -> ExtractedField:
    return manual_field(parse_decimal(value))


def shipment_from_fixture(fx: dict[str, Any], shipment_id: str | None = None) -> Shipment:
    per_doc = _per_document(fx)
    sb = {p: f.value for p, f in per_doc["shipping_bill"].items()}
    exporter = fx["exporter"]
    items = []
    for n, it in enumerate(fx["items"]):
        items.append(
            LineItem(
                line_no=n,
                description=manual_field(sb.get(f"items[{n}].description")),
                hs_code=manual_field(normalise_hs(sb.get(f"items[{n}].hs_code"))),
                quantity=_dec_field(sb.get(f"items[{n}].quantity")),
                uqc=manual_field(sb.get(f"items[{n}].uqc")),
                unit_price=_dec_field(it.get("unit_price_fc")),
                amount=_dec_field(it.get("amount_fc")),
                fob_inr=_dec_field(sb.get(f"items[{n}].fob_inr")),
                net_weight_kg=_dec_field(sb.get(f"items[{n}].net_weight_kg")),
                gross_weight_kg=_dec_field(sb.get(f"items[{n}].gross_weight_kg")),
                fibre=manual_field(it.get("fibre")),
            )
        )
    return Shipment(
        id=shipment_id or fx["case_id"],
        label=fx.get("label") or fx["case_id"],
        mode_of_input="documents",
        exporter=Party(
            name=manual_field(sb.get("exporter.name")),
            address=manual_field(exporter.get("address")),
            iec=manual_field(sb.get("exporter.iec")),
            gstin=manual_field(sb.get("exporter.gstin")),
            ad_code=manual_field(sb.get("exporter.ad_code")),
        ),
        consignee=Party(
            name=manual_field(sb.get("consignee.name")),
            address=manual_field(fx["consignee"].get("address")),
            country=manual_field(sb.get("consignee.country")),
        ),
        destination_country=fx.get("destination_country"),
        transport_mode=fx.get("transport_mode"),
        incoterm=manual_field(sb.get("incoterm")),
        currency=manual_field(sb.get("currency")),
        invoice_value=_dec_field(sb.get("invoice_value")),
        freight=_dec_field(fx.get("freight_fc")),
        insurance=_dec_field(fx.get("insurance_fc")),
        fob_inr=_dec_field(sb.get("fob_inr")),
        sb_number=manual_field(sb.get("sb_number")),
        sb_date=manual_field(sb.get("sb_date")),
        igst_payment=manual_field(sb.get("igst_payment")),
        lut_ref=manual_field(sb.get("lut_ref")),
        schemes_declared=manual_field(list(fx.get("schemes_declared") or [])),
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
        consignee=Party(country=manual_field(req.destination_country.upper())),
        incoterm=manual_field(req.incoterm.upper()),
        fob_inr=manual_field(req.fob_inr),
        sb_date=manual_field(req.sb_date),
        igst_payment=manual_field(req.igst_payment),
        lut_ref=manual_field(req.lut_ref),
        schemes_declared=manual_field(list(req.schemes_declared)),
        authorisations=list(req.authorisations),
        cenvat_itc_availed=req.cenvat_itc_availed,
        is_reexport=req.is_reexport,
        items=[
            LineItem(
                line_no=0,
                description=manual_field(req.product_desc),
                hs_code=manual_field(normalise_hs(req.hs_code)),
                quantity=manual_field(req.quantity),
                uqc=manual_field(req.uqc),
                fob_inr=manual_field(req.fob_inr),
                fibre=manual_field(req.fibre),
            )
        ],
    )


_T = TypeVar("_T")
_CANONICAL_ORDER: tuple[DocType, ...] = ("shipping_bill", "invoice", "packing_list", "purchase_order")
_VALUE_ORDER: tuple[DocType, ...] = ("invoice", "purchase_order", "shipping_bill", "packing_list")
_ITEM_KEY_RE = re.compile(r"^items\[(\d+)\]\.(.+)$")
_SCHEME_LOOKUP: dict[str, Scheme] = {s.lower(): s for s in SCHEMES}
_SCHEME_LOOKUP["dbk"] = "Drawback"


def _clean_text(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = " ".join(value.split())
    return cleaned or None


def _parse_decimal_opt(raw: str | None) -> Decimal | None:
    cleaned = _clean_text(raw)
    if cleaned is None:
        return None
    try:
        return strict_parse_decimal(cleaned)
    except (TypeError, ValueError):
        return None


def _parse_date_opt(raw: str | None) -> date | None:
    cleaned = _clean_text(raw)
    if cleaned is None:
        return None
    try:
        return parse_date(cleaned)
    except (TypeError, ValueError):
        return None


def _parse_hs_opt(raw: str | None) -> str | None:
    cleaned = _clean_text(raw)
    if cleaned is None:
        return None
    strict = strict_normalise_hs(cleaned)
    return strict if strict is not None else None


def _parse_igst(raw: str | None) -> str | None:
    cleaned = _clean_text(raw)
    if cleaned is None:
        return None
    token = cleaned.upper().replace("-", "_").replace(" ", "_")
    if token == "LUT" or "WITHOUT_PAYMENT" in token or token == "UNDER_LUT":
        return "LUT"
    if token in {"IGST_PAID", "PAID"} or "WITH_PAYMENT" in token:
        return "IGST_PAID"
    return None


def _parse_schemes(raw: str | None) -> list[Scheme] | None:
    if raw is None:
        return None
    cleaned = raw.strip()
    if not cleaned or cleaned.lower() in {"none", "nil", "n/a", "-"}:
        return []
    found: list[Scheme] = []
    for part in re.split(r"[,;/+|]+", cleaned):
        tok = part.strip().lower()
        scheme = _SCHEME_LOOKUP.get(tok)
        if scheme and scheme not in found:
            found.append(scheme)
    return found


def _with_value(src: ExtractedField[Any], parsed: _T | None) -> ExtractedField[_T]:
    return ExtractedField(
        value=parsed,
        raw_text=src.raw_text if src.raw_text is not None else (src.value if isinstance(src.value, str) else None),
        confidence=src.confidence,
        source=src.source,
        doc_id=src.doc_id,
        page=src.page,
        snippet=src.snippet,
        verified_in_source=src.verified_in_source,
        user_edited=src.user_edited,
    )


def _merge_per_document(
    base: dict[DocType, dict[str, ExtractedField[str]]],
    documents: Sequence[Document],
) -> dict[DocType, dict[str, ExtractedField[str]]]:
    merged: dict[DocType, dict[str, ExtractedField[str]]] = {d: dict(fields) for d, fields in base.items()}
    for doc in documents:
        bucket = merged.setdefault(doc.doc_type, {})
        for path, field in doc.fields.items():
            existing = bucket.get(path)
            if existing is not None and existing.user_edited and not field.user_edited:
                continue
            incoming = field if field.doc_id is not None else field.model_copy(update={"doc_id": doc.id})
            bucket[path] = incoming
    return merged


def _pick_doc_field(
    per_doc: dict[DocType, dict[str, ExtractedField[str]]],
    path: str,
    order: Sequence[DocType] = _CANONICAL_ORDER,
) -> ExtractedField[str] | None:
    for doc_type in order:
        f = per_doc.get(doc_type, {}).get(path)
        if (
            f is not None
            and f.user_edited
            and (_clean_text(f.value) is not None or _clean_text(f.raw_text) is not None)
        ):
            return f
    for doc_type in order:
        f = per_doc.get(doc_type, {}).get(path)
        if f is not None and (_clean_text(f.value) is not None or _clean_text(f.raw_text) is not None):
            return f
    return None


def _resolve_field(
    per_doc: dict[DocType, dict[str, ExtractedField[str]]],
    path: str,
    parser: Callable[[str | None], _T | None],
    manual_fallback: ExtractedField[_T] | None = None,
    order: Sequence[DocType] = _CANONICAL_ORDER,
) -> ExtractedField[_T]:
    doc_field = _pick_doc_field(per_doc, path, order)
    if manual_fallback is not None and manual_fallback.user_edited:
        if doc_field is None or not doc_field.user_edited:
            return manual_fallback
    if doc_field is not None:
        raw = doc_field.value if doc_field.value is not None else doc_field.raw_text
        return _with_value(doc_field, parser(raw))
    if manual_fallback is not None:
        return manual_fallback
    return ExtractedField()


def _item_indices(per_doc: dict[DocType, dict[str, ExtractedField[str]]], manual_items: list[LineItem]) -> list[int]:
    indices = {item.line_no for item in manual_items}
    for fields in per_doc.values():
        for key in fields:
            m = _ITEM_KEY_RE.match(key)
            if m:
                indices.add(int(m.group(1)))
    return sorted(indices)


def build_shipment(
    manual: ShipmentCreate | Shipment | None,
    documents: Sequence[Document],
    *,
    shipment_id: str | None = None,
) -> Shipment:
    """Merge optional manual input and extracted documents into one canonical Shipment (H5)."""
    sid = (
        shipment_id
        or (manual.id if isinstance(manual, Shipment) else None)
        or next((d.shipment_id for d in documents if d.shipment_id), None)
        or uuid.uuid4().hex[:12]
    )
    base_shipment = shipment_from_manual(manual, shipment_id=sid) if isinstance(manual, ShipmentCreate) else manual
    base_per_doc = base_shipment.per_document if base_shipment is not None else {}
    per_doc = _merge_per_document(base_per_doc, documents)

    base_items = {it.line_no: it for it in (base_shipment.items if base_shipment is not None else [])}
    items: list[LineItem] = []
    for n in _item_indices(per_doc, list(base_items.values())):
        mi = base_items.get(n)
        items.append(
            LineItem(
                line_no=n,
                description=_resolve_field(
                    per_doc, f"items[{n}].description", _clean_text, mi.description if mi else None
                ),
                hs_code=_resolve_field(per_doc, f"items[{n}].hs_code", _parse_hs_opt, mi.hs_code if mi else None),
                quantity=_resolve_field(
                    per_doc, f"items[{n}].quantity", _parse_decimal_opt, mi.quantity if mi else None
                ),
                uqc=_resolve_field(
                    per_doc,
                    f"items[{n}].uqc",
                    lambda v: normalise_uqc(v.rstrip(".")) if _clean_text(v) else None,
                    mi.uqc if mi else None,
                ),
                unit_price=_resolve_field(
                    per_doc, f"items[{n}].unit_price", _parse_decimal_opt, mi.unit_price if mi else None, _VALUE_ORDER
                ),
                amount=_resolve_field(
                    per_doc, f"items[{n}].amount", _parse_decimal_opt, mi.amount if mi else None, _VALUE_ORDER
                ),
                fob_inr=_resolve_field(per_doc, f"items[{n}].fob_inr", _parse_decimal_opt, mi.fob_inr if mi else None),
                net_weight_kg=_resolve_field(
                    per_doc, f"items[{n}].net_weight_kg", _parse_decimal_opt, mi.net_weight_kg if mi else None
                ),
                gross_weight_kg=_resolve_field(
                    per_doc, f"items[{n}].gross_weight_kg", _parse_decimal_opt, mi.gross_weight_kg if mi else None
                ),
                fibre=mi.fibre if mi is not None else ExtractedField(),
            )
        )

    base_exp = base_shipment.exporter if base_shipment is not None else Party()
    base_con = base_shipment.consignee if base_shipment is not None else Party()
    consignee_country = _resolve_field(
        per_doc, "consignee.country", lambda v: normalise_code(_clean_text(v)), base_con.country
    )
    dest_field = _resolve_field(per_doc, "destination_country", lambda v: normalise_code(_clean_text(v)))
    destination_country = (
        dest_field.value
        or consignee_country.value
        or (base_shipment.destination_country if base_shipment is not None else None)
    )

    fob_inr = _resolve_field(per_doc, "fob_inr", _parse_decimal_opt, base_shipment.fob_inr if base_shipment else None)
    if fob_inr.value is None and items and all(it.fob_inr.value is not None for it in items):
        total_fob = sum((it.fob_inr.value for it in items if it.fob_inr.value is not None), Decimal(0))
        fob_inr = ExtractedField(value=total_fob, source="manual", confidence=1.0)

    exporter_name = _resolve_field(per_doc, "exporter.name", _clean_text, base_exp.name)
    label = (
        (base_shipment.label if base_shipment is not None and base_shipment.label else None)
        or exporter_name.value
        or (items[0].description.value if items and items[0].description.value else None)
        or sid
    )

    return Shipment(
        id=sid,
        label=label,
        mode_of_input="documents" if documents else (base_shipment.mode_of_input if base_shipment else "manual"),
        exporter=Party(
            name=exporter_name,
            address=_resolve_field(per_doc, "exporter.address", _clean_text, base_exp.address),
            iec=_resolve_field(per_doc, "exporter.iec", lambda v: normalise_code(_clean_text(v)), base_exp.iec),
            gstin=_resolve_field(per_doc, "exporter.gstin", lambda v: normalise_code(_clean_text(v)), base_exp.gstin),
            ad_code=_resolve_field(
                per_doc, "exporter.ad_code", lambda v: normalise_code(_clean_text(v)), base_exp.ad_code
            ),
        ),
        consignee=Party(
            name=_resolve_field(per_doc, "consignee.name", _clean_text, base_con.name),
            address=_resolve_field(per_doc, "consignee.address", _clean_text, base_con.address),
            country=consignee_country,
        ),
        destination_country=destination_country,
        transport_mode=base_shipment.transport_mode if base_shipment is not None else None,
        incoterm=_resolve_field(
            per_doc,
            "incoterm",
            lambda v: normalise_incoterm(v) or normalise_code(_clean_text(v)),
            base_shipment.incoterm if base_shipment else None,
        ),
        currency=_resolve_field(
            per_doc,
            "currency",
            lambda v: normalise_currency(v) or normalise_code(_clean_text(v)),
            base_shipment.currency if base_shipment else None,
        ),
        invoice_value=_resolve_field(
            per_doc, "invoice_value", _parse_decimal_opt, base_shipment.invoice_value if base_shipment else None
        ),
        freight=_resolve_field(
            per_doc, "freight", _parse_decimal_opt, base_shipment.freight if base_shipment else None, _VALUE_ORDER
        ),
        insurance=_resolve_field(
            per_doc, "insurance", _parse_decimal_opt, base_shipment.insurance if base_shipment else None, _VALUE_ORDER
        ),
        fob_inr=fob_inr,
        sb_number=_resolve_field(
            per_doc,
            "sb_number",
            lambda v: normalise_code(_clean_text(v)),
            base_shipment.sb_number if base_shipment else None,
        ),
        sb_date=_resolve_field(per_doc, "sb_date", _parse_date_opt, base_shipment.sb_date if base_shipment else None),
        igst_payment=_resolve_field(
            per_doc, "igst_payment", _parse_igst, base_shipment.igst_payment if base_shipment else None
        ),
        lut_ref=_resolve_field(per_doc, "lut_ref", _clean_text, base_shipment.lut_ref if base_shipment else None),
        schemes_declared=_resolve_field(
            per_doc, "schemes_declared", _parse_schemes, base_shipment.schemes_declared if base_shipment else None
        ),
        authorisations=list(base_shipment.authorisations) if base_shipment is not None else [],
        cenvat_itc_availed=base_shipment.cenvat_itc_availed if base_shipment is not None else None,
        is_reexport=base_shipment.is_reexport if base_shipment is not None else False,
        items=items,
        per_document=per_doc,
    )
