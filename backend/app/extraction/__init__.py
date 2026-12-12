"""Document extraction: PDF text -> LLM (value + snippet) -> span-verified fields."""

from .extract import extract_document
from .pdf_text import PdfText, read_pdf
from .schemas import SPECS, DocSpec, FieldOut
from .span import UNVERIFIED_CAP, verify_field

__all__ = [
    "SPECS",
    "UNVERIFIED_CAP",
    "DocSpec",
    "FieldOut",
    "PdfText",
    "extract_document",
    "read_pdf",
    "verify_field",
]
