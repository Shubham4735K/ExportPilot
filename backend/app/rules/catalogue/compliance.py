"""Mandatory-field compliance rules (SPEC R12). Run only on document-based shipments.

Only what the corpus states ships (CLAUDE.md rule 4):
- CMP-IEC-001  FTP 2023 para 2.05(a): no export without an IEC.
- CMP-GSTIN-001 DGFT MSME e-commerce handbook p11: an exporter must obtain a GST number.
- CMP-AD-001   same handbook: the bank's AD code "may be noted", so a warning, not a blocker.
- CMP-LUT-001  Notification 37/2017-Central Tax + Circular 8/8/2017-GST: LUT/bond is an a priori requirement
               for export without payment of integrated tax.
- CMP-CLAIM-001 Customs PN 01/2021 (Bengaluru) + PN 34/2021 (Mangaluru): if RoDTEP is not claimed in the
               shipping bill, no RoDTEP accrues. RoDTEP only: the corpus says nothing similar for RoSCTL/Drawback.
Not shipped (extraction_gaps.md): IEC/GSTIN format, GSTIN check character and PAN-vs-IEC (G16: the structure of
these numbers is not in the corpus).
"""

from __future__ import annotations

from app.models import FieldRef, IncentiveResult, Rule, Shipment, ValidationFinding
from app.normalise.validators import normalise_code

from ..helpers import describe, disagreements, doc_values, evidence, make_finding
from ..registry import corpus_rule, finding_rule, register


def _sb(s: Shipment, path: str) -> str | None:
    f = s.per_document.get("shipping_bill", {}).get(path)
    return f.value if f else None


def _ref(path: str, value: str | None) -> list[FieldRef]:
    return [FieldRef(doc_type="shipping_bill", field_path=path, value=value)]


@finding_rule("CMP-IEC-001", "compliance", "blocker", "IEC missing or inconsistent", ["IEC-REQUIRED"])
def iec(s: Shipment) -> list[ValidationFinding]:
    out = []
    value = _sb(s, "exporter.iec") or s.exporter.iec.value
    if not (value or "").strip():
        out.append(make_finding("CMP-IEC-001", "No IEC is given; no export may be made without an IEC.",
                                refs=_ref("exporter.iec", value), fix="Enter the IEC issued by DGFT."))  # fmt: skip
    diff = disagreements(doc_values(s, "exporter.iec"), normalise_code)
    if diff:
        out.append(make_finding("CMP-IEC-001", f"IEC differs: {describe(diff)}", refs=evidence(diff, "exporter.iec"),
                                fix="Use the same IEC on every document."))  # fmt: skip
    return out


@finding_rule("CMP-GSTIN-001", "compliance", "blocker", "GSTIN missing", ["GSTIN-REQUIRED"])
def gstin(s: Shipment) -> list[ValidationFinding]:
    value = _sb(s, "exporter.gstin") or s.exporter.gstin.value
    if (value or "").strip():
        return []
    return [make_finding("CMP-GSTIN-001", "No GSTIN is given; an exporter is required to obtain a GST number.",
                         refs=_ref("exporter.gstin", value),
                         fix="Enter the GSTIN from the GST registration.")]  # fmt: skip


@finding_rule("CMP-AD-001", "compliance", "warning", "AD code missing on shipping bill", ["AD-CODE"])
def ad_code(s: Shipment) -> list[ValidationFinding]:
    value = _sb(s, "exporter.ad_code")
    if value:
        return []
    return [make_finding("CMP-AD-001", "The shipping bill has no AD (authorised dealer) code of the bank branch.",
                         refs=_ref("exporter.ad_code", None),
                         fix="Note the AD code of the bank branch on the shipping bill.")]  # fmt: skip


@finding_rule("CMP-LUT-001", "compliance", "blocker", "IGST not paid and no LUT", ["CMP-LUT"])
def lut(s: Shipment) -> list[ValidationFinding]:
    mode, ref = s.igst_payment.value, s.lut_ref.value
    refs = _ref("igst_payment", mode) + _ref("lut_ref", ref)
    if mode is None:
        return [make_finding("CMP-LUT-001", "The shipping bill declares neither IGST payment nor an LUT. "
                             "An LUT (or bond) is required before exporting without paying integrated tax.",
                             refs=refs, fix="Furnish an LUT (or bond) and quote it on the shipping bill, or pay IGST.")]  # fmt: skip
    if mode == "LUT" and not (ref or "").strip():
        return [make_finding("CMP-LUT-001", "Export under LUT, but no LUT reference is given.", refs=refs,
                             fix="Quote the LUT reference on the shipping bill.")]  # fmt: skip
    return []


# CMP-CLAIM-001 needs the incentive results, so the engine calls claim_findings() after eligibility.
_prov, _cites = corpus_rule("CMP-CLAIM")
register(
    Rule(id="CMP-CLAIM-001", area="compliance", severity="blocker", title="RoDTEP not claimed on the shipping bill",
         cites=["CMP-CLAIM"], provenance=_prov, version="1"),
    citations=_cites,
)  # fmt: skip


def claim_findings(s: Shipment, incentives: list[IncentiveResult]) -> list[ValidationFinding]:
    declared = set(s.schemes_declared.value or [])
    lines = [i for i in incentives if i.scheme == "RoDTEP" and i.status == "eligible"]
    if not lines or "RoDTEP" in declared:
        return []
    return [make_finding("CMP-CLAIM-001",
                         "RoDTEP is eligible but not claimed on the shipping bill. If it is not claimed there, no "
                         "RoDTEP accrues, and the claim cannot be changed after the EGM is filed.",
                         refs=_ref("schemes_declared", ",".join(sorted(declared)) or None),
                         fix="Claim RoDTEP (RODTEPY) for each item on the shipping bill, with the RD001 declaration.")]  # fmt: skip
