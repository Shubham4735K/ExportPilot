"""Mandatory-field compliance rules (SPEC R12). Run only on document-based shipments."""

from __future__ import annotations

from app.models import FieldRef, IncentiveResult, Rule, Shipment, ValidationFinding
from app.normalise.validators import gstin_problems, iec_problems, normalise_code

from ..helpers import describe, disagreements, doc_values, evidence, make_finding
from ..registry import finding_rule, project_provenance, register

P = project_provenance("6.4 Compliance (R12)")


def _sb(s: Shipment, path: str) -> str | None:
    f = s.per_document.get("shipping_bill", {}).get(path)
    return f.value if f else None


@finding_rule("CMP-IEC-001", "compliance", "blocker", "IEC missing, malformed or inconsistent", P)
def iec(s: Shipment) -> list[ValidationFinding]:
    out = []
    value = _sb(s, "exporter.iec") or s.exporter.iec.value
    for problem in iec_problems(value):
        out.append(make_finding("CMP-IEC-001", problem,
                                refs=[FieldRef(doc_type="shipping_bill", field_path="exporter.iec", value=value)],
                                fix="Enter the 10-character IEC issued by DGFT."))  # fmt: skip
    diff = disagreements(doc_values(s, "exporter.iec"), normalise_code)
    if diff:
        out.append(make_finding("CMP-IEC-001", f"IEC differs: {describe(diff)}", refs=evidence(diff, "exporter.iec")))
    return out


@finding_rule("CMP-GSTIN-001", "compliance", "blocker", "GSTIN missing or invalid", P)
def gstin(s: Shipment) -> list[ValidationFinding]:
    value = _sb(s, "exporter.gstin") or s.exporter.gstin.value
    iec_value = _sb(s, "exporter.iec") or s.exporter.iec.value
    problems = gstin_problems(value, iec_value)
    if not problems:
        return []
    return [make_finding("CMP-GSTIN-001", "; ".join(problems),
                         refs=[FieldRef(doc_type="shipping_bill", field_path="exporter.gstin", value=value)],
                         fix="Copy the GSTIN exactly from the GST registration certificate.")]  # fmt: skip


@finding_rule("CMP-AD-001", "compliance", "blocker", "AD code missing on shipping bill", P)
def ad_code(s: Shipment) -> list[ValidationFinding]:
    value = _sb(s, "exporter.ad_code")
    if value:
        return []
    return [make_finding("CMP-AD-001", "The shipping bill has no AD (Authorised Dealer) code.",
                         refs=[FieldRef(doc_type="shipping_bill", field_path="exporter.ad_code", value=None)],
                         fix="Register the AD code with Customs (ICEGATE) and enter it on the shipping bill.")]  # fmt: skip


@finding_rule("CMP-LUT-001", "compliance", "blocker", "IGST not paid and no LUT", P)
def lut(s: Shipment) -> list[ValidationFinding]:
    mode, ref = s.igst_payment.value, s.lut_ref.value
    refs = [FieldRef(doc_type="shipping_bill", field_path="igst_payment", value=mode),
            FieldRef(doc_type="shipping_bill", field_path="lut_ref", value=ref)]  # fmt: skip
    if mode is None:
        return [make_finding("CMP-LUT-001", "Neither IGST payment nor an LUT is declared on the shipping bill.",
                             refs=refs, fix="Export under LUT (quote the LUT ARN) or pay IGST.")]  # fmt: skip
    if mode == "LUT" and not ref:
        return [make_finding("CMP-LUT-001", "Export under LUT but no LUT reference is given.", refs=refs,
                             fix="Enter the LUT ARN on the shipping bill.")]  # fmt: skip
    return []


# CMP-CLAIM runs after incentives are known. The corpus only supports a warning (extraction_gaps G5).
register(
    Rule(
        id="CMP-CLAIM-001", area="compliance", severity="warning",
        title="Scheme not declared on the shipping bill", provenance=P, version="1",
    )
)  # fmt: skip


def claim_findings(s: Shipment, incentives: list[IncentiveResult]) -> list[ValidationFinding]:
    declared = set(s.schemes_declared.value or [])
    out = []
    for scheme in sorted({i.scheme for i in incentives if i.status == "eligible"} - declared):
        out.append(make_finding("CMP-CLAIM-001", f"{scheme} is eligible but not declared on the shipping bill.",
                                refs=[FieldRef(doc_type="shipping_bill", field_path="schemes_declared",
                                               value=",".join(sorted(declared)) or None)],
                                fix=f"Declare the {scheme} claim on the shipping bill at filing."))  # fmt: skip
    return out
