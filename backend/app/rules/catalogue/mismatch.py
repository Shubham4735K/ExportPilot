"""Cross-document mismatch rules (SPEC R8, R9). Exact match after normalisation; no tolerances (R10 is out).

Each rule cites verified corpus candidates in data/rules/rules_candidates.json (CLAUDE.md rule 4):
SB-DECLARATION is FTP 2023 para 8.02(a); DBK-* are 77/2023 and the JNCH Drawback FAQ; CIF-DEFINITION is HTE.
MM-INCO-001 is not shipped: no corpus text requires one Incoterm on every document (extraction_gaps G15).
"""

from __future__ import annotations

from decimal import Decimal

from app.models import Shipment, ValidationFinding
from app.normalise.validators import (
    normalise_amount,
    normalise_code,
    normalise_hs,
    normalise_party_name,
    normalise_uqc,
    parse_decimal,
)

from ..helpers import describe, disagreements, doc_values, evidence, make_finding
from ..registry import finding_rule


def _items(s: Shipment) -> range:
    return range(len(s.items))


@finding_rule("MM-VAL-001", "mismatch", "blocker", "Invoice value differs between documents", ["SB-DECLARATION"])
def invoice_value(s: Shipment) -> list[ValidationFinding]:
    docs = ("invoice", "shipping_bill", "purchase_order")
    currencies = {normalise_code(v) for _, v in doc_values(s, "currency", docs)}
    if len(currencies) > 1:
        return []  # different currencies: no FX in v1 (R7 out), so no comparison
    diff = disagreements(doc_values(s, "invoice_value", docs), normalise_amount)
    if not diff:
        return []
    return [make_finding("MM-VAL-001", f"Invoice value: {describe(diff)}", refs=evidence(diff, "invoice_value"),
                         fix="Correct the value so the shipping bill states the same value as the invoice and the export "
                             "contract (FTP 2023 para 8.02(a)).")]  # fmt: skip


@finding_rule(
    "MM-QTY-001",
    "mismatch",
    "blocker",
    "Quantity differs between documents",
    ["SB-DECLARATION", "DBK-UNIT-BASIS", "DBK-PACKING-WEIGHT"],
)
def quantity(s: Shipment) -> list[ValidationFinding]:
    out = []
    for n in _items(s):
        qty = dict(doc_values(s, f"items[{n}].quantity"))
        uqc = dict(doc_values(s, f"items[{n}].uqc"))
        pairs = [(d, f"{q} {uqc.get(d, '')}".strip()) for d, q in qty.items()]

        def norm(v: str, _u=uqc) -> tuple:
            q, _, u = v.partition(" ")
            return parse_decimal(q), normalise_uqc(u or None)

        diff = disagreements(pairs, norm)
        if diff:
            out.append(make_finding("MM-QTY-001", f"Line {n + 1} quantity: {describe(diff)}", line_no=n,
                                    refs=evidence(diff, f"items[{n}].quantity"),
                                    fix="Recount and correct the document that is wrong; the shipping bill "
                                        "quantity is used for incentive caps."))  # fmt: skip
    return out


@finding_rule(
    "MM-HS-001", "mismatch", "blocker", "HS code differs between documents", ["SB-DECLARATION", "DBK-CLASSIFICATION"]
)
def hs_code(s: Shipment) -> list[ValidationFinding]:
    out = []
    for n in _items(s):
        vals = doc_values(s, f"items[{n}].hs_code", ("invoice", "packing_list", "shipping_bill"))
        diff = disagreements(vals, normalise_hs)
        if not diff:
            continue
        codes = {c for _, _, c in diff if c}
        same6 = len({c[:6] for c in codes}) == 1
        detail = f"Line {n + 1} HS code: {describe(diff)}"
        if same6:
            detail += " (same 6-digit subheading, different 8-digit tariff line: rates differ by tariff line)"
        out.append(make_finding("MM-HS-001", detail, line_no=n, refs=evidence(diff, f"items[{n}].hs_code"),
                                fix="Confirm the 8-digit ITC-HS code and correct the other documents. "
                                    "Incentives are not computed until the codes agree."))  # fmt: skip
    return out


@finding_rule(
    "MM-WT-001", "mismatch", "blocker", "Weight differs between packing list and shipping bill", ["DBK-PACKING-WEIGHT"]
)
def weight(s: Shipment) -> list[ValidationFinding]:
    out = []
    for n in _items(s):
        for field in ("net_weight_kg", "gross_weight_kg"):
            path = f"items[{n}].{field}"
            diff = disagreements(doc_values(s, path, ("packing_list", "shipping_bill", "invoice")),
                                 lambda v: normalise_amount(v, 3))  # fmt: skip
            if diff:
                label = field.replace("_kg", "").replace("_", " ")
                out.append(make_finding("MM-WT-001", f"Line {n + 1} {label} (kg): {describe(diff)}", line_no=n,
                                        refs=evidence(diff, path)))  # fmt: skip
    return out


@finding_rule("MM-CONS-001", "mismatch", "blocker", "Consignee differs between documents", ["SB-DECLARATION"])
def consignee(s: Shipment) -> list[ValidationFinding]:
    out = []
    diff = disagreements(doc_values(s, "consignee.name"), normalise_party_name)
    if diff:
        out.append(make_finding("MM-CONS-001", f"Consignee name: {describe(diff)}",
                                refs=evidence(diff, "consignee.name"),
                                fix="Use the consignee named in the export contract on every document (FTP 2023 para 8.02(a))."))  # fmt: skip
    cdiff = disagreements(doc_values(s, "consignee.country"), normalise_code)
    if cdiff:
        out.append(make_finding("MM-CONS-001", f"Consignee country: {describe(cdiff)}",
                                refs=evidence(cdiff, "consignee.country")))  # fmt: skip
    return out


_FREIGHT_TERMS = {"CIF", "CFR"}


@finding_rule(
    "MM-FOB-001",
    "mismatch",
    "blocker",
    "FOB on shipping bill not reconciled with CIF/CFR invoice",
    ["DBK-UNIT-BASIS", "CIF-DEFINITION"],
)
def fob_reconciliation(s: Shipment) -> list[ValidationFinding]:
    inv = dict(doc_values(s, "incoterm", ("invoice",)))
    if normalise_code(inv.get("invoice")) not in _FREIGHT_TERMS:
        return []
    cur = {normalise_code(v) for _, v in doc_values(s, "currency", ("invoice", "shipping_bill"))}
    if len(cur) > 1:
        return []
    get = lambda doc, p: parse_decimal(dict(doc_values(s, p, (doc,))).get(doc))  # noqa: E731
    value, freight, insurance = get("invoice", "invoice_value"), get("invoice", "freight"), get("invoice", "insurance")
    sb_fob = get("shipping_bill", "fob_fc")
    if value is None or sb_fob is None:
        return []
    expected = value - (freight or Decimal(0)) - (insurance or Decimal(0))
    if normalise_amount(expected) == normalise_amount(sb_fob):
        return []
    detail = (f"Invoice {inv['invoice']} value {value} − freight {freight or 0} − insurance {insurance or 0} = "
              f"{expected}, but the shipping bill declares FOB {sb_fob}.")  # fmt: skip
    return [make_finding("MM-FOB-001", detail,
                         refs=[*evidence([("invoice", str(value), value)], "invoice_value"),
                               *evidence([("shipping_bill", str(sb_fob), sb_fob)], "fob_fc")],
                         fix=f"Declare FOB {expected} on the shipping bill (deduct freight and insurance). "
                             "Incentives are computed on the declared FOB, so they are overstated until fixed.")]  # fmt: skip
