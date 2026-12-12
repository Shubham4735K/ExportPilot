"""PDF text layer via PyMuPDF. Scanned PDFs (no text layer) are reported, not guessed (OCR is task H6)."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

import pymupdf

MIN_TEXT_CHARS = 20


@dataclass(frozen=True)
class PdfText:
    pages: list[str]
    sha256: str

    @property
    def has_text(self) -> bool:
        return sum(len(p.strip()) for p in self.pages) >= MIN_TEXT_CHARS


def read_pdf(path: Path | str) -> PdfText:
    data = Path(path).read_bytes()
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        pages = [page.get_text() for page in doc]
    return PdfText(pages=pages, sha256=hashlib.sha256(data).hexdigest())
