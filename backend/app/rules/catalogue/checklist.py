"""Document checklist (SPEC §6.4 CL-*). Drives the Checklist step; not part of the findings."""

from __future__ import annotations

from app.models import ChecklistItem, Shipment

BASE = [
    ("invoice", "Commercial invoice: value, quantity and terms of sale; basis for the shipping bill."),
    ("packing_list", "Packing list: quantities and weights Customs checks against the invoice."),
    ("shipping_bill", "Shipping bill: the legal export declaration; FOB and scheme claims are taken from it."),
    ("purchase_order", "Purchase order / sales contract: proves the agreed price, quantity and incoterm."),
]


def checklist(s: Shipment, doc_status: dict[str, str] | None = None) -> list[ChecklistItem]:
    doc_status = doc_status or {}
    items = [ChecklistItem(doc_type=d, required=True, reason=r) for d, r in BASE]
    if s.igst_payment.value != "IGST_PAID":
        items.append(ChecklistItem(doc_type="lut", required=True,
                                   reason="LUT (Letter of Undertaking): needed to export without paying IGST."))  # fmt: skip
    if "AA" in s.authorisations or "DFIA" in s.authorisations:
        items.append(ChecklistItem(doc_type="authorisation_copy", required=True,
                                   reason="Advance Authorisation / DFIA copy: exports against it change RoDTEP "
                                          "(Appendix 4RE) and remove AIR drawback."))  # fmt: skip
    if "EPCG" in s.authorisations:
        items.append(ChecklistItem(doc_type="epcg_authorisation", required=True,
                                   reason="EPCG authorisation copy: export obligation is tracked against it."))  # fmt: skip
    items.append(ChecklistItem(doc_type="scheme_declaration", required=True,
                               reason="Declare RoDTEP / RoSCTL / Drawback on the shipping bill at filing."))  # fmt: skip
    for it in items:
        it.status = doc_status.get(it.doc_type, "missing")  # type: ignore[assignment]
    return items
