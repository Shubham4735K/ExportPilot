"""Document extraction: PDF text / OCR / vision -> LLM (value + snippet) -> span-verified fields (H4, H6)."""

from .extract import OCR_VERIFIED_CAP, VISION_CONFIDENCE_CAP, extract, extract_document
from .pdf_text import PdfText, ocr_pdf_bytes, read_pdf, render_pdf_pages_png
from .schemas import SPECS, DocSpec, FieldOut
from .span import UNVERIFIED_CAP, verify_field

__all__ = [
    "OCR_VERIFIED_CAP",
    "SPECS",
    "UNVERIFIED_CAP",
    "VISION_CONFIDENCE_CAP",
    "DocSpec",
    "FieldOut",
    "PdfText",
    "extract",
    "extract_document",
    "ocr_pdf_bytes",
    "read_pdf",
    "render_pdf_pages_png",
    "verify_field",
]
