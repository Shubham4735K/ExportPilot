"""pdfplumber page extraction: the only part of the chunker that opens a PDF.

Each page comes back as a RawPage:
  - rate-schedule pages (detected from the plain text) keep their plain lines; they are summarised per
    chapter, never chunked row by row;
  - other pages are split at a two-column gutter if there is one (FTP 2023 is two-column), and each column
    ("region") is read top to bottom with ruled tables pulled out as whole tables, so a table row is never
    broken across lines of prose.
"""

from __future__ import annotations

from pathlib import Path

import pdfplumber

from .text import find_gutter, rate_page_flags
from .types import RawPage, RawTable, Region


def _table_rows(raw: list[list[str | None]]) -> list[list[str]]:
    rows = [[" ".join((cell or "").split()) for cell in row] for row in raw]
    rows = [row for row in rows if any(row)]
    if not rows:
        return []
    width = max(len(row) for row in rows)
    rows = [row + [""] * (width - len(row)) for row in rows]
    keep = [c for c in range(width) if any(row[c] for row in rows)]  # drop columns empty in every row
    return [[row[c] for c in keep] for row in rows]


def _usable(rows: list[list[str]]) -> bool:
    """A real table: at least 2 rows with at least 2 filled cells (a single ruled box is just text)."""
    return sum(1 for row in rows if sum(bool(c) for c in row) >= 2) >= 2


def _find_tables_safe(region) -> list:
    """Run pdfplumber find_tables without stalling on pages packed with decorative vector curves/rects."""
    n_lines = len(region.lines)
    n_rects = len(region.rects)
    if n_lines < 4 and n_rects < 4:
        return []
    if len(region.curves) > 400 or n_rects > 300:
        if n_lines >= 6:
            return region.find_tables(
                table_settings={"vertical_strategy": "lines_strict", "horizontal_strategy": "lines_strict"}
            )
        return []
    return region.find_tables()


def _region_items(region) -> Region:
    tables = []
    for table in _find_tables_safe(region):
        rows = _table_rows(table.extract())
        if _usable(rows):
            tables.append((table.bbox, rows))
    text_part = region
    for bbox, _ in tables:
        text_part = text_part.outside_bbox(bbox, strict=False)
    entries: list[tuple[float, int, str | RawTable]] = []
    for order, line in enumerate(text_part.extract_text_lines(return_chars=False)):
        entries.append((line["top"], order, line["text"]))
    for order, (bbox, rows) in enumerate(tables):
        entries.append((bbox[1], 10_000 + order, RawTable(rows)))
    entries.sort(key=lambda e: (e[0], e[1]))
    return [item for _, _, item in entries]


def _plain_lines(page) -> list[str]:
    return [ln.strip() for ln in (page.extract_text() or "").splitlines() if ln.strip()]


def read_page(page, page_no: int, plain: list[str], is_rate: bool) -> RawPage:
    if is_rate:
        return RawPage(page=page_no, is_rate=True, regions=[list(plain)])
    x0, top, x1, bottom = page.bbox
    gutter = find_gutter([(w["x0"], w["x1"]) for w in page.extract_words()], x0, x1)
    if gutter is None:
        regions = [_region_items(page)]
    else:
        regions = [
            _region_items(page.crop((x0, top, gutter, bottom), strict=False)),
            _region_items(page.crop((gutter, top, x1, bottom), strict=False)),
        ]
    return RawPage(page=page_no, is_rate=False, regions=regions)


def read_pdf(path: Path) -> list[RawPage]:
    with pdfplumber.open(path) as doc:
        plain = [_plain_lines(page) for page in doc.pages]
        flags = rate_page_flags(plain)
        return [read_page(page, i, plain[i - 1], flags[i - 1]) for i, page in enumerate(doc.pages, start=1)]
