"""PDF -> Document: PyMuPDF text, LLM extraction (value + snippet), span verification. Raw strings only:
normalising and parsing (Decimal, dates, HS) happens later in app.normalise (H3/H5)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path

from app.llm import LLMClient, LLMError
from app.models import DocType, Document, ExtractedField

from .pdf_text import read_pdf
from .schemas import SPECS, DocSpec
from .span import verify_field

RULES = (
    "Return `header` (one object per field) and `items` (one object per 'Item N' block, in document order). "
    "For every field: `value` = the text exactly as written (no unit conversion, no reformatting, no maths); "
    "`snippet` = the exact line from the document that contains the value, copied verbatim; "
    "`confidence` = 0 to 1. If the document does not show a field, use null for value and snippet. "
    "Never compute, convert or infer a value, and never use a value from outside the document."
)


def build_instructions(spec: DocSpec) -> str:
    head = "\n".join(f"- {spec.attr(k)}: usually labelled '{label}'" for k, label in spec.header.items())
    item = "\n".join(f"- {spec.attr(k)}: usually labelled '{label}'" for k, label in spec.item.items())
    return f"Document type: {spec.title}.\n{RULES}\n\nHeader fields:\n{head}\n\nItem fields:\n{item}"


def _failed(doc: Document, message: str) -> Document:
    return doc.model_copy(update={"status": "failed", "warnings": [*doc.warnings, message]})


def extract_document(
    client: LLMClient,
    pdf_path: Path | str,
    doc_type: DocType,
    *,
    shipment_id: str = "",
    doc_id: str | None = None,
    now: datetime | None = None,
) -> Document:
    path = Path(pdf_path)
    spec = SPECS[doc_type]
    pdf = read_pdf(path)
    doc = Document(
        id=doc_id or uuid.uuid4().hex,
        shipment_id=shipment_id,
        doc_type=doc_type,
        filename=path.name,
        sha256=pdf.sha256,
        pages=len(pdf.pages),
        input_mode="pdf_text",
        status="extracted",
        fields={},
        warnings=[],
        uploaded_at=now or datetime.now(UTC),
    )
    if not pdf.has_text:
        return _failed(doc, "No text layer found (scanned or image PDF); enter the fields manually.")

    text = "\n".join(f"[page {i}]\n{t}" for i, t in enumerate(pdf.pages, start=1))
    try:
        result = client.extract(spec.model, text, instructions=build_instructions(spec))
    except LLMError as e:
        return _failed(doc, f"Extraction failed ({type(e).__name__}); enter the fields manually.")

    data = result.data
    fields: dict[str, ExtractedField] = {}
    for key in spec.header:
        fields[key] = verify_field(getattr(data.header, spec.attr(key)), pdf.pages, doc_id=doc.id)
    for n, item in enumerate(data.items):
        for key in spec.item:
            fields[f"items[{n}].{key}"] = verify_field(getattr(item, spec.attr(key)), pdf.pages, doc_id=doc.id)

    warnings: list[str] = []
    if result.repaired:
        warnings.append("The model reply needed one repair retry.")
    unverified = [k for k, f in fields.items() if f.value is not None and not f.verified_in_source]
    if unverified:
        warnings.append(f"{len(unverified)} field(s) could not be matched to the PDF text: {', '.join(unverified)}")
    if not data.items:
        warnings.append("No line items were found.")
    return doc.model_copy(update={"fields": fields, "warnings": warnings})
