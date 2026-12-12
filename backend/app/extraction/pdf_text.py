"""PDF text layer via PyMuPDF, page rendering, and optional OCR for scanned documents (PLAN H4, H6)."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

import pymupdf

MIN_TEXT_CHARS = 20
_WINDOWS_TESSERACT = Path(r"C:\Program Files\Tesseract-OCR")


@dataclass(frozen=True)
class PdfText:
    pages: list[str]
    sha256: str

    @property
    def has_text(self) -> bool:
        return sum(len(p.strip()) for p in self.pages) >= MIN_TEXT_CHARS


def _load_bytes(source: Path | str | bytes) -> bytes:
    return source if isinstance(source, bytes) else Path(source).read_bytes()


def _extract_pages_from_bytes(data: bytes) -> list[str]:
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        return [page.get_text() for page in doc]


def read_pdf(source: Path | str | bytes) -> PdfText:
    data = _load_bytes(source)
    return PdfText(pages=_extract_pages_from_bytes(data), sha256=hashlib.sha256(data).hexdigest())


def render_pdf_pages_png(source: Path | str | bytes, *, dpi: int = 150, max_pages: int = 5) -> list[bytes]:
    """Render up to `max_pages` PDF pages to PNG bytes for vision-capable LLM extraction (H6)."""
    data = _load_bytes(source)
    images: list[bytes] = []
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        for page in list(doc)[:max_pages]:
            pix = page.get_pixmap(dpi=dpi)
            images.append(pix.tobytes("png"))
    return images


def _find_tesseract() -> str | None:
    exe = shutil.which("tesseract")
    if exe:
        return exe
    candidate = _WINDOWS_TESSERACT / "tesseract.exe"
    if candidate.exists():
        os.environ["PATH"] = f"{_WINDOWS_TESSERACT}{os.pathsep}{os.environ.get('PATH', '')}"
        return str(candidate)
    return None


def _ocrmypdf_cmd() -> list[str] | None:
    exe = shutil.which("ocrmypdf")
    if exe:
        return [exe]
    try:
        probe = subprocess.run(
            [sys.executable, "-m", "ocrmypdf", "--version"], capture_output=True, text=True, timeout=10
        )
        return [sys.executable, "-m", "ocrmypdf"] if probe.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def ocr_pdf_bytes(data: bytes, *, timeout_s: int = 60) -> list[str] | None:
    """Run local `ocrmypdf` on scanned PDF bytes when Tesseract + ocrmypdf are available, else None."""
    tesseract = _find_tesseract()
    cmd = _ocrmypdf_cmd()
    if not tesseract or not cmd:
        return None
    try:
        langs_out = subprocess.run([tesseract, "--list-langs"], capture_output=True, text=True, timeout=10)
        langs = {
            ln.strip() for ln in (langs_out.stdout + langs_out.stderr).splitlines() if ln.strip() and " " not in ln
        }
    except (OSError, subprocess.TimeoutExpired):
        return None
    if "eng" not in langs:
        return None
    lang = "eng+hin" if "hin" in langs else "eng"

    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "in.pdf"
        dst = Path(tmp) / "out.pdf"
        src.write_bytes(data)
        try:
            proc = subprocess.run(
                [*cmd, "--skip-text", "--deskew", "--rotate-pages", "-l", lang, str(src), str(dst)],
                capture_output=True,
                text=True,
                timeout=timeout_s,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        if proc.returncode != 0 or not dst.exists():
            return None
        pages = _extract_pages_from_bytes(dst.read_bytes())
        return pages if sum(len(p.strip()) for p in pages) >= MIN_TEXT_CHARS else None
