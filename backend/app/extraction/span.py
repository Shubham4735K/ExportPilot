"""Anti-hallucination check (SPEC §6.2): the quoted snippet must exist in the PDF text, and the value must be
inside the snippet. Otherwise confidence is capped at 0.3 and the field is flagged unverified for the user."""

from __future__ import annotations

import unicodedata

from app.models import ExtractedField

from .schemas import FieldOut

UNVERIFIED_CAP = 0.3


def norm(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def find_page(snippet: str, pages: list[str]) -> int | None:
    """1-based page containing the snippet (normalised), or None."""
    needle = norm(snippet)
    if not needle:
        return None
    for i, page in enumerate(pages, start=1):
        if needle in norm(page):
            return i
    return None


def verify_field(out: FieldOut, pages: list[str], *, doc_id: str | None = None) -> ExtractedField[str]:
    value = (out.value or "").strip() or None
    if value is None:
        return ExtractedField(value=None, confidence=0.0, source="pdf_text", doc_id=doc_id)
    confidence = min(max(out.confidence, 0.0), 1.0)
    snippet = (out.snippet or "").strip() or None
    page = find_page(snippet, pages) if snippet else None
    verified = page is not None and norm(value) in norm(snippet or "")
    if not verified:
        confidence = min(confidence, UNVERIFIED_CAP)
    return ExtractedField(
        value=value,
        raw_text=snippet,
        confidence=confidence,
        source="pdf_text",
        doc_id=doc_id,
        page=page,
        snippet=snippet,
        verified_in_source=verified,
    )
