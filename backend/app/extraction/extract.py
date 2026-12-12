"""PDF/Image -> Document: text layer, OCR or vision fallback (H6), LLM extraction, span verification (H4)."""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime
from pathlib import Path

from app.llm import LLMClient, LLMError, build_client
from app.models import DocType, Document, ExtractedField
from app.models.shipment import FieldSource

from .pdf_text import ocr_pdf_bytes, read_pdf, render_pdf_pages_png
from .schemas import SPECS, DocSpec, FieldOut
from .span import UNVERIFIED_CAP, verify_field

OCR_VERIFIED_CAP = 0.75
VISION_CONFIDENCE_CAP = 0.55

_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}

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


def _is_image_bytes(data: bytes, filename: str = "") -> bool:
    if Path(filename).suffix.lower() in _IMAGE_EXTS:
        return True
    if data.startswith(b"RIFF"):
        return data[8:12] == b"WEBP"  # RIFF is also WAV/AVI: only WEBP is an image
    return data.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"BM", b"II*\x00", b"MM\x00*"))


def _vision_field(out: FieldOut, *, doc_id: str | None) -> ExtractedField[str]:
    """Vision/photo extractions lack a selectable text layer, so confidence is capped and marked lower-confidence."""
    value = (out.value or "").strip() or None
    if value is None:
        return ExtractedField(value=None, confidence=0.0, source="vision", doc_id=doc_id)
    snippet = (out.snippet or "").strip() or None
    cap = VISION_CONFIDENCE_CAP if snippet else UNVERIFIED_CAP
    confidence = min(max(out.confidence, 0.0), cap)
    return ExtractedField(
        value=value,
        raw_text=snippet,
        confidence=confidence,
        source="vision",
        doc_id=doc_id,
        page=1,
        snippet=snippet,
        verified_in_source=False,
    )


def _extract_from_text_pages(
    client: LLMClient,
    doc: Document,
    spec: DocSpec,
    pages: list[str],
    *,
    field_source: FieldSource,
    confidence_cap: float | None = None,
    extra_warnings: list[str] | None = None,
) -> Document:
    text = "\n".join(f"[page {i}]\n{t}" for i, t in enumerate(pages, start=1))
    try:
        result = client.extract(spec.model, text, instructions=build_instructions(spec))
    except LLMError as e:
        return _failed(doc, f"Extraction failed ({type(e).__name__}); enter the fields manually.")

    data = result.data
    fields: dict[str, ExtractedField] = {}
    for key in spec.header:
        fields[key] = _apply_source_and_cap(
            verify_field(getattr(data.header, spec.attr(key)), pages, doc_id=doc.id),
            field_source=field_source,
            confidence_cap=confidence_cap,
        )
    for n, item in enumerate(data.items):
        for key in spec.item:
            fields[f"items[{n}].{key}"] = _apply_source_and_cap(
                verify_field(getattr(item, spec.attr(key)), pages, doc_id=doc.id),
                field_source=field_source,
                confidence_cap=confidence_cap,
            )

    warnings = list(extra_warnings or [])
    if result.repaired:
        warnings.append("The model reply needed one repair retry.")
    unverified = [k for k, f in fields.items() if f.value is not None and not f.verified_in_source]
    if unverified:
        warnings.append(f"{len(unverified)} field(s) could not be matched to the PDF text: {', '.join(unverified)}")
    if not data.items:
        warnings.append("No line items were found.")
    return doc.model_copy(update={"fields": fields, "warnings": warnings})


def _apply_source_and_cap(
    field: ExtractedField[str], *, field_source: FieldSource, confidence_cap: float | None
) -> ExtractedField[str]:
    updates: dict = {}
    if field_source != field.source:
        updates["source"] = field_source
    if confidence_cap is not None and field.value is not None and field.confidence > confidence_cap:
        updates["confidence"] = confidence_cap
    return field.model_copy(update=updates) if updates else field


def _extract_from_images(
    client: LLMClient,
    doc: Document,
    spec: DocSpec,
    images: list[bytes],
    *,
    reason_warning: str,
) -> Document:
    try:
        result = client.extract(spec.model, None, images=images, instructions=build_instructions(spec))
    except LLMError as e:
        return _failed(doc, f"Vision extraction failed ({type(e).__name__}); enter the fields manually.")

    data = result.data
    fields: dict[str, ExtractedField] = {}
    for key in spec.header:
        fields[key] = _vision_field(getattr(data.header, spec.attr(key)), doc_id=doc.id)
    for n, item in enumerate(data.items):
        for key in spec.item:
            fields[f"items[{n}].{key}"] = _vision_field(getattr(item, spec.attr(key)), doc_id=doc.id)

    warnings = [reason_warning]
    if result.repaired:
        warnings.append("The model reply needed one repair retry.")
    if not data.items:
        warnings.append("No line items were found.")
    return doc.model_copy(update={"input_mode": "vision", "fields": fields, "warnings": warnings})


def extract_document(
    client: LLMClient,
    pdf_path: Path | str,
    doc_type: DocType,
    *,
    shipment_id: str = "",
    doc_id: str | None = None,
    now: datetime | None = None,
    allow_ocr: bool = False,
    allow_vision: bool = False,
) -> Document:
    path = Path(pdf_path)
    raw_bytes = path.read_bytes()
    return extract(
        raw_bytes,
        doc_type,
        doc_id or uuid.uuid4().hex,
        client=client,
        filename=path.name,
        shipment_id=shipment_id,
        now=now,
        allow_ocr=allow_ocr,
        allow_vision=allow_vision,
    )


def extract(
    doc_bytes: bytes,
    doc_type: DocType,
    doc_id: str,
    *,
    client: LLMClient | None = None,
    filename: str | None = None,
    shipment_id: str = "",
    now: datetime | None = None,
    allow_ocr: bool = True,
    allow_vision: bool = True,
) -> Document:
    """Extract fields from raw PDF or phone-photo image bytes (PLAN §6.3, H4, H6)."""
    llm = client or build_client()
    spec = SPECS[doc_type]
    name = filename or f"{doc_type}.pdf"
    sha = hashlib.sha256(doc_bytes).hexdigest()
    ts = now or datetime.now(UTC)

    if _is_image_bytes(doc_bytes, name):
        doc = Document(
            id=doc_id,
            shipment_id=shipment_id,
            doc_type=doc_type,
            filename=name,
            sha256=sha,
            pages=1,
            input_mode="vision",
            status="extracted",
            fields={},
            warnings=[],
            uploaded_at=ts,
        )
        return _extract_from_images(
            llm,
            doc,
            spec,
            [doc_bytes],
            reason_warning="Lower confidence: extracted from image/phone photo via vision (no digital text layer).",
        )

    try:
        pdf = read_pdf(doc_bytes)
    except Exception as exc:  # corrupt, encrypted or not a PDF at all: PyMuPDF raises its own error types
        doc = Document(
            id=doc_id,
            shipment_id=shipment_id,
            doc_type=doc_type,
            filename=name,
            sha256=sha,
            pages=0,
            input_mode="pdf_text",
            status="extracted",
            fields={},
            warnings=[],
            uploaded_at=ts,
        )
        return _failed(doc, f"Could not open the file as a PDF ({type(exc).__name__}); upload a PDF or a photo.")
    doc = Document(
        id=doc_id,
        shipment_id=shipment_id,
        doc_type=doc_type,
        filename=name,
        sha256=pdf.sha256,
        pages=len(pdf.pages),
        input_mode="pdf_text",
        status="extracted",
        fields={},
        warnings=[],
        uploaded_at=ts,
    )
    if pdf.has_text:
        return _extract_from_text_pages(llm, doc, spec, pdf.pages, field_source="pdf_text")

    if allow_ocr:
        ocr_pages = ocr_pdf_bytes(doc_bytes)
        if ocr_pages is not None:
            ocr_doc = doc.model_copy(update={"input_mode": "ocr"})
            return _extract_from_text_pages(
                llm,
                ocr_doc,
                spec,
                ocr_pages,
                field_source="ocr",
                confidence_cap=OCR_VERIFIED_CAP,
                extra_warnings=["Lower confidence: scanned PDF processed via OCR; review extracted fields."],
            )

    if allow_vision:
        images = render_pdf_pages_png(doc_bytes)
        if images:
            return _extract_from_images(
                llm,
                doc,
                spec,
                images,
                reason_warning="Lower confidence: scanned PDF extracted via vision (no selectable text layer).",
            )

    return _failed(doc, "No text layer found (scanned or image PDF); enter the fields manually.")
