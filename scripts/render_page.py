"""Render a page (or a band around a token) of a corpus PDF to PNG for visual verification.

usage: python scripts/render_page.py <pdf> <page 1-based> <out.png> [token] [pad_pt] [scale]
Used to check rules and rate rows against page images. Coordinates come from the text layer of data/corpus_ocr (same geometry); pixels from data/corpus.
"""
import sys
from pathlib import Path

import pdfplumber
import pypdfium2 as pdfium

pdf, page_no, out = sys.argv[1], int(sys.argv[2]), sys.argv[3]
token = sys.argv[4] if len(sys.argv) > 4 else None
pad = float(sys.argv[5]) if len(sys.argv) > 5 else 40
scale = float(sys.argv[6]) if len(sys.argv) > 6 else 2.0

root = Path("C:/College/Hackathons/Logithon/data")
src = root / "corpus" / pdf
ocr = root / "corpus_ocr" / pdf

doc = pdfium.PdfDocument(str(src))
page = doc[page_no - 1]
img = page.render(scale=scale).to_pil()
if token:
    with pdfplumber.open(ocr) as d:
        p = d.pages[page_no - 1]
        words = [w for w in p.extract_words() if w["text"] == token]
        if not words:
            sys.exit(f"token {token!r} not on page {page_no}")
        w = words[0]
        sx, sy = img.width / float(p.width), img.height / float(p.height)
        top = max(0, (w["top"] - pad) * sy)
        bottom = min(img.height, (w["bottom"] + pad) * sy)
        img = img.crop((0, top, img.width, bottom))
img.save(out)
print(out, img.size)
