"""Document checklist. Drives the Checklist step; not part of the findings.

Every item cites the corpus (CLAUDE.md rule 4):
- FTP 2023 para 2.06(a) (MANDATORY-EXPORT-DOCS): bill of lading, commercial invoice cum packing list, shipping bill.
- JNCH Drawback FAQ (DBK-CLAIM-DOCS): export contract with a drawback claim.
- Notification 37/2017-CT + Circular 8/8/2017-GST (CMP-LUT): LUT/bond when IGST is not paid.
- Customs PN 01/2021 + 34/2021 (CMP-CLAIM): RoDTEP claim and RD001 declaration on the shipping bill.
Not listed, because the corpus does not support them: authorisation copies for AA/DFIA/EPCG (no corpus text asks
for a copy with the export documents).
"""

from __future__ import annotations

from app.models import DOC_TYPES, ChecklistItem, Shipment

from ..registry import corpus_rule

_MANDATORY = "FTP 2023 para 2.06(a) lists it as a mandatory document for export"


def checklist(s: Shipment, doc_status: dict[str, str] | None = None) -> list[ChecklistItem]:
    doc_status = doc_status or {}
    _, mandatory = corpus_rule("MANDATORY-EXPORT-DOCS")
    _, dbk_docs = corpus_rule("DBK-CLAIM-DOCS")
    items = [
        ChecklistItem(doc_type="invoice", required=True, citations=list(mandatory),
                      reason=f"Commercial invoice: {_MANDATORY} (with the packing list)."),
        ChecklistItem(doc_type="packing_list", required=True, citations=list(mandatory),
                      reason=f"Packing list: {_MANDATORY} (a separate invoice and packing list are accepted)."),
        ChecklistItem(doc_type="shipping_bill", required=True, citations=list(mandatory),
                      reason=f"Shipping bill / bill of export: {_MANDATORY}."),
        ChecklistItem(doc_type="bill_of_lading", required=True, citations=list(mandatory),
                      reason=f"Bill of lading / airway bill: {_MANDATORY}. Not read by this tool in v1."),
        ChecklistItem(doc_type="purchase_order", required=False, citations=list(dbk_docs),
                      reason="Export contract / purchase order: a drawback claim is accompanied by a copy of the "
                             "export contract or letter of credit (Drawback FAQ)."),
    ]  # fmt: skip
    if s.igst_payment.value != "IGST_PAID":
        _, lut = corpus_rule("CMP-LUT")
        items.append(ChecklistItem(doc_type="lut", required=True, citations=list(lut),
                                   reason="Letter of Undertaking (or bond): an a priori requirement for export "
                                          "without payment of integrated tax (Circular 8/8/2017-GST)."))  # fmt: skip
    _, claim = corpus_rule("CMP-CLAIM")
    items.append(ChecklistItem(doc_type="rodtep_declaration", required=False, citations=list(claim),
                               reason="RoDTEP claim (RODTEPY) and RD001 declaration on the shipping bill: if RoDTEP "
                                      "is not claimed there, no RoDTEP accrues (Customs PN 01/2021)."))  # fmt: skip
    for it in items:
        if it.doc_type in DOC_TYPES:
            it.status = doc_status.get(it.doc_type, "missing")  # type: ignore[assignment]
        else:
            it.status = "not uploadable"
    return items
