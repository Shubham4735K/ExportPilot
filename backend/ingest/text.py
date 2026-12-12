"""Pure, PDF-free helpers for the chunker. Everything here works on strings and numbers, so it is unit-tested
with synthetic input (tests/unit/retrieval/test_chunker.py).
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

# ------------------------------------------------------------------------------------------------ tokens
# bge-small-en-v1.5 uses BERT WordPiece (512-token window). No tokenizer is installed, and the committed
# chunks.jsonl must not depend on what a teammate has installed, so V1 uses a fixed, deliberately
# pessimistic estimate: short words = 1 piece, long words split every 5 characters, digit runs every
# 2 digits, each punctuation mark 1. V2 should assert the real tokenizer count stays <= 512.
_PIECES = re.compile(r"[^\W\d_]+|\d+|[^\w\s]", re.UNICODE)


def count_tokens(text: str) -> int:
    n = 0
    for piece in _PIECES.findall(text):
        if piece[0].isdigit():
            n += math.ceil(len(piece) / 2)
        elif piece[0].isalpha():
            n += 1 if len(piece) <= 7 else 1 + math.ceil((len(piece) - 7) / 5)
        else:
            n += 1
    return n


# ------------------------------------------------------------------------------------------- clean lines
_CID = re.compile(r"\(cid:\d+\)")
_INVISIBLE = re.compile("[�​‌‍﻿­]")
_SPACES = re.compile(r"[ \t ]+")


def _is_pua(ch: str) -> bool:
    return 0xE000 <= ord(ch) <= 0xF8FF


def _is_devanagari(ch: str) -> bool:
    return 0x0900 <= ord(ch) <= 0x097F


def _is_legacy_glyph(ch: str) -> bool:
    """Latin-1 supplement letters/signs: how legacy Hindi fonts (Kruti Dev style) come out in the text layer."""
    return 0x00A1 <= ord(ch) <= 0x00FF and ch not in "°±×÷§©®«»·"


@dataclass(frozen=True)
class CleanResult:
    text: str | None  # None = line dropped
    reason: str | None  # "hindi" | "glyph_junk" | "empty"


def clean_line(raw: str) -> CleanResult:
    """Normalise one extracted line, or drop it if it is Hindi or font-encoding junk.

    bge-small-en is English-only, so Devanagari lines are set aside (counted, not embedded). Lines made of
    private-use glyphs or legacy-font Latin-1 junk carry no recoverable text.
    """
    text = _INVISIBLE.sub("", _CID.sub("", raw))
    text = _SPACES.sub(" ", text).strip()
    if not text:
        return CleanResult(None, "empty")
    letters = sum(ch.isalpha() for ch in text) or 1
    if sum(_is_pua(ch) for ch in text) >= 2:
        return CleanResult(None, "glyph_junk")
    deva = sum(_is_devanagari(ch) for ch in text)
    if deva >= 3 and deva >= 0.3 * letters:
        return CleanResult(None, "hindi")
    legacy = sum(_is_legacy_glyph(ch) for ch in text)
    if legacy >= 2 and legacy >= 0.04 * len(text):
        return CleanResult(None, "glyph_junk")
    if not any(ch.isalnum() for ch in text):
        return CleanResult(None, "empty")
    return CleanResult(text, None)


# ---------------------------------------------------------------------------------------- page furniture
_PAGE_NUMBER = re.compile(r"^\W*\d{1,4}\W*$")
FURNITURE_EDGE = 3  # lines at the top and bottom of a page that may be running headers/footers


def _edge_size(n_lines: int) -> int:
    """Edge lines to inspect for running headers/footers without swallowing the middle of short pages."""
    if n_lines <= 2:
        return n_lines
    return min(FURNITURE_EDGE, (n_lines - 1) // 2)


def furniture_key(line: str) -> str:
    return re.sub(r"\d+", "#", line.lower()).strip()


def find_furniture(pages: Sequence[Sequence[str]], min_share: float = 0.3, min_pages: int = 3) -> set[str]:
    """Keys of lines that repeat at the top/bottom edge of many pages (running headers, footers)."""
    if len(pages) < min_pages:
        return set()
    counts: Counter[str] = Counter()
    for lines in pages:
        k = _edge_size(len(lines))
        edge = list(lines[:k]) + list(lines[-k:]) if k else []
        counts.update({furniture_key(ln) for ln in edge if len(ln) <= 100})
    threshold = max(min_pages, math.ceil(min_share * len(pages)))
    return {key for key, n in counts.items() if n >= threshold}


def furniture_positions(lines: Sequence[str], furniture: set[str]) -> set[int]:
    """Indexes of furniture lines and bare page numbers at a page's (or column's) top and bottom edges."""
    n = len(lines)
    k = _edge_size(n)
    return {
        i
        for i, line in enumerate(lines)
        if (i < k or i >= n - k) and (furniture_key(line) in furniture or _PAGE_NUMBER.match(line))
    }


# ------------------------------------------------------------------------------------------------ columns
def find_gutter(
    spans: Sequence[tuple[float, float]], left: float, right: float, max_cross_share: float = 0.03
) -> float | None:
    """x-coordinate of a two-column gutter, or None for a single-column page.

    spans: (x0, x1) of each word. A gutter is a vertical line in the middle 40-60% of the page that almost
    no word crosses, with at least 25% of the words on each side. When a gap spans multiple x positions,
    picks the midpoint of the widest minimal-crossing run so the split stays centered between columns.
    """
    if len(spans) < 40:
        return None
    width = right - left
    candidates: list[tuple[int, float]] = []
    x = left + 0.40 * width
    while x <= left + 0.60 * width:
        crossing = sum(1 for x0, x1 in spans if x0 < x < x1)
        candidates.append((crossing, x))
        x += 2.0
    if not candidates:
        return None
    min_crossing = min(c for c, _ in candidates)
    if min_crossing > max(2, max_cross_share * len(spans)):
        return None
    best_xs = [cx for c, cx in candidates if c == min_crossing]
    runs: list[list[float]] = [[best_xs[0]]]
    for cx in best_xs[1:]:
        if cx - runs[-1][-1] <= 2.5:
            runs[-1].append(cx)
        else:
            runs.append([cx])
    mid_page = 0.5 * (left + right)
    best_run = max(runs, key=lambda r: (len(r), -abs(0.5 * (r[0] + r[-1]) - mid_page)))
    gutter = 0.5 * (best_run[0] + best_run[-1])
    left_n = sum(1 for x0, x1 in spans if x1 <= gutter)
    right_n = sum(1 for x0, x1 in spans if x0 >= gutter)
    if min(left_n, right_n) < 0.25 * len(spans):
        return None
    return gutter


# ---------------------------------------------------------------------------------------------- rate rows
# A rate-schedule row: optional serial/entry number, a tariff item (4, 6 or 8 digits), then text that holds a
# rate (a percentage, "Nil" or a decimal). Rates are NOT read here: the chunker only needs to recognise rows
# so that rate pages become one summary per chapter instead of row-by-row chunks (SPEC §5.2).
_ROW_WITH_ENTRY = re.compile(r"^\W*(\d{1,5})\s+(\d{8})\b(.*)$")
_ROW = re.compile(r"^\W*(\d{4}|\d{6}|\d{8})(?![\d.,/-])\b(.*)$")
_RATE_TOKEN = re.compile(r"\d+(?:\.\d+)?\s?%|\bNil\b|\b\d+\.\d+\b|\bRs\.?\s*\d+(?:\.\d+)?", re.IGNORECASE)
# A tariff heading with a description but no rate, e.g. "6104 Women's or girls' suits, ..." / "610302 Jackets".
_CODE_HEADING = re.compile(r"^\W*(\d{4}|\d{6})\s+([A-Z][^\d%]{3,})$")
_SCHEDULE_HEADER_HINT = re.compile(
    r"(?:rodtep|drawback)\s*rate|rate\s*as\s*%|value\s*cap|cap\s*\(?\s*rs\.?", re.IGNORECASE
)
_COL_RATE_CAP_SUB = re.compile(
    r"(column\s*\((?P<col>[456])\)\s*(?:,\s*the\s+entr(?:y|ies)\s+)?)"
    r"(?P<val>[“\"']?\s*(?:\d+(?:\.\d+)?\s?%|Rs\.?\s*\d+(?:\.\d+)?|\d+(?:\.\d+)?|Nil)\s*[”\"']?)",
    re.IGNORECASE,
)
_TARIFF_INSERT_RATE = re.compile(
    r"(against\s+tariff\s+item\s+\d{4,8}[^\n;]*?\b(?:rate|cap)\b[^\n;]*?)"
    r"(?P<val>[“\"']?\s*(?:\d+(?:\.\d+)?\s?%|Rs\.?\s*\d+(?:\.\d+)?)\s*[”\"']?)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class RateRow:
    code: str
    rest: str


def parse_rate_row(line: str) -> RateRow | None:
    m = _ROW_WITH_ENTRY.match(line)
    if m and _RATE_TOKEN.search(m.group(3)):
        return RateRow(m.group(2), m.group(3).strip())
    m = _ROW.match(line)
    if m and _RATE_TOKEN.search(m.group(2)):
        return RateRow(m.group(1), m.group(2).strip())
    return None


def parse_code_heading(line: str) -> tuple[str, str] | None:
    m = _CODE_HEADING.match(line)
    return (m.group(1), m.group(2).strip()) if m else None


def is_rate_page(lines: Sequence[str], min_rows: int = 5, min_share: float = 0.2) -> bool:
    rows = sum(1 for ln in lines if parse_rate_row(ln))
    return rows >= min_rows and rows >= min_share * max(1, len(lines))


def has_schedule_table_header(lines: Sequence[str]) -> bool:
    """True when a page carries schedule rate/cap column headings (e.g. split or tail schedule pages)."""
    joined = " ".join(lines[:20])
    return bool(_SCHEDULE_HEADER_HINT.search(joined))


def is_schedule_table(rows: Sequence[Sequence[str]]) -> bool:
    """True when a ruled table's header denotes schedule rate/cap columns rather than prose policy data."""
    if not rows:
        return False
    header = " ".join(rows[0])
    return bool(_SCHEDULE_HEADER_HINT.search(header)) or is_column_number_row(header)


def redact_amendment_rates(text: str) -> tuple[str, int]:
    """Redact individual duty rate/cap values inside schedule amendment prose without fabricating text."""
    redactions = 0

    def _sub_col(m: re.Match[str]) -> str:
        nonlocal redactions
        redactions += 1
        tag = "[RATE_REDACTED]" if m.group("col") == "4" or "%" in m.group("val") else "[CAP_REDACTED]"
        return f"{m.group(1)}{tag}"

    def _sub_tariff(m: re.Match[str]) -> str:
        nonlocal redactions
        redactions += 1
        tag = "[RATE_REDACTED]" if "%" in m.group("val") else "[CAP_REDACTED]"
        return f"{m.group(1)}{tag}"

    out = _COL_RATE_CAP_SUB.sub(_sub_col, text)
    out = _TARIFF_INSERT_RATE.sub(_sub_tariff, out)
    return out, redactions


def rate_page_flags(pages: Sequence[Sequence[str]], schedule_doc_share: float = 0.3) -> list[bool]:
    """Which pages of one document are rate-schedule pages.

    Strict test everywhere (>= 5 rows and >= 20% of lines). In a schedule document (>= 30% of pages pass the
    strict test) a relaxed test also applies (>= 3 rows and >= 5% of lines, or >= 1 rate row on a page with
    a schedule rate/cap column header), because wrapped goods descriptions or final tail pages have fewer rows.
    Prose documents keep the strict test, so a policy table that happens to list tariff items (e.g. HBP's
    tariff-rate-quota table) is not taken for a schedule.
    """
    strict = [is_rate_page(lines) for lines in pages]
    if not pages or sum(strict) < schedule_doc_share * len(pages):
        return strict
    return [
        s
        or is_rate_page(lines, min_rows=3, min_share=0.05)
        or (any(parse_rate_row(ln) for ln in lines) and has_schedule_table_header(lines))
        for s, lines in zip(strict, pages, strict=True)
    ]


def description_words(text: str) -> str:
    """Goods description without any token that holds a digit (so no rate, cap or count leaks into a summary)."""
    words = []
    for word in text.replace("%", " ").split():
        if any(ch.isdigit() for ch in word) or not any(ch.isalpha() for ch in word) or word.lower() == "nil":
            continue
        words.append(word)
    return " ".join(words).strip(" ,;:-.")


# ------------------------------------------------------------------------------------------------ headings
@dataclass(frozen=True)
class Heading:
    level: int  # 1 = chapter/schedule/appendix/annexure/section; 2+ = numbered paragraph or serial
    ref: str  # "Chapter 4", "Schedule 1", "4.55", "(7)", "10"
    label: str  # text used in section_path
    title: str = ""  # text after the ref on the same line (schedules, appendices)


# Level-1 headings must stand alone or be followed by a separator ("Schedule 1: Rates of ...",
# "Appendix 4R - RoDTEP Schedule ..."), so a wrapped sentence such as "Appendix 4RE (for AA/SEZ/EOU units) at
# the DGFT website" is not mistaken for one.
_CHAPTER = re.compile(r"^\W*(?:CHAPTER|Chapter)\s*[-–—]?\s*(\d{1,2}[A-Z]?)\s*$")
_SCHEDULE = re.compile(r"^(?:SCHEDULE|Schedule)\s*[-–—]?\s*(\d{1,2}|[IVX]{1,4})\s*(?:[:.\-–—]\s*(.*))?$")
_APPENDIX = re.compile(r"^(?:APPENDIX|Appendix)\s*[-–—]?\s*(\d{1,2}[A-Z]{0,3})\s*(?:[-–—:]\s*(.*))?$")
_ANNEXURE = re.compile(r"^(?:ANNEXURE|Annexure)\s*[-–—]?\s*([A-Z0-9]{1,3})?\s*$")
_SECTION = re.compile(r"^SECTION\s*[-–—]\s*(\d{1,2})\s*$")
_PARA = re.compile(r"^(\d{1,2}\.\d{1,3}(?:\.\d{1,3})?)\.?\s+([A-Z(\"'“].*)$")
_SERIAL_PAREN = re.compile(r"^\((\d{1,2})\)\s+(\S.*)$")
_SERIAL_DOT = re.compile(r"^(\d{1,2})\.\s+([A-Z].*)$")
_COLUMN_NUMBERS = re.compile(r"^(?:[`'‘]?\(\d{1,2}\)\s*)+$")


def short_label(text: str, limit: int = 80) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0]
    return cut + "…"


def is_column_number_row(line: str) -> bool:
    """'(1) (2) (3) (4)': schedule column numbering, never a serial heading."""
    return bool(_COLUMN_NUMBERS.match(line))


def parse_heading(line: str) -> Heading | None:
    if is_column_number_row(line):
        return None
    if m := _CHAPTER.match(line):
        return Heading(1, f"Chapter {m.group(1)}", f"Chapter {m.group(1)}")
    if m := _SECTION.match(line):
        return Heading(1, f"Section {m.group(1)}", f"Section {m.group(1)}")
    if m := _SCHEDULE.match(line):
        title = (m.group(2) or "").strip()
        if title and title[0].islower():  # "Schedule 2. of ..." inside a sentence
            return None
        ref = f"Schedule {m.group(1)}"
        return Heading(1, ref, short_label(f"{ref} {title}".strip()), title)
    if m := _APPENDIX.match(line):
        ref = f"Appendix {m.group(1)}"
        title = (m.group(2) or "").strip()
        return Heading(1, ref, short_label(f"{ref} {title}".strip()), title)
    if m := _ANNEXURE.match(line):
        ref = f"Annexure {m.group(1)}" if m.group(1) else "Annexure"
        return Heading(1, ref, ref)
    if m := _PARA.match(line):
        ref = m.group(1)
        return Heading(ref.count(".") + 1, ref, short_label(line))
    if m := _SERIAL_PAREN.match(line):
        return Heading(2, f"({m.group(1)})", short_label(line))
    if m := _SERIAL_DOT.match(line):
        return Heading(2, m.group(1), short_label(line))
    return None


def is_title_line(line: str) -> bool:
    """A short line that can follow 'Chapter 4' as its title (e.g. 'Duty Exemption / Remission Schemes')."""
    return 3 <= len(line) <= 70 and not line.rstrip().endswith((".", ";", ",")) and parse_heading(line) is None


# --------------------------------------------------------------------------------------------- schemes
_SCHEME_MENTIONS = {
    "RoDTEP": re.compile(r"\bRoDTEP\b|Remission of Duties and Taxes on Exported Products", re.IGNORECASE),
    "RoSCTL": re.compile(r"\bRoSCTL\b|Rebate of State and Central Taxes and Levies", re.IGNORECASE),
    "Drawback": re.compile(r"\bdrawback\b", re.IGNORECASE),
}


def schemes_mentioned(text: str) -> set[str]:
    return {scheme for scheme, rx in _SCHEME_MENTIONS.items() if rx.search(text)}


# --------------------------------------------------------------------------------------------- OCR quality
_PIPE_IN_TOKEN = re.compile(r"[A-Za-z0-9]\|[A-Za-z0-9]")
_GARBLED_ORDINAL = re.compile(r"\b\d+[lI]'[stnd]+\b")
_GARBLED_MONTH = re.compile(r"\b\d+[oO][A-Z][a-z]{2,}\b")
_GARBLED_DIGIT_O = re.compile(r"\b\d+[oO]\d+\b")
_GARBLED_MIXED_CASE = re.compile(r"\b[a-z][A-Z]{2,}[a-rt-z]\w*\b")
_NOTIF_HEADER_HINT = re.compile(r"\bnotifi\w*\s*(?:no\.?|number)?\s*:", re.IGNORECASE)


def detect_ocr_issues(
    text: str,
    *,
    expected_notification_no: str | None = None,
    text_layer: str = "",
    manifest_notes: str = "",
    is_first_page: bool = False,
) -> list[str]:
    """Detect corrupted OCR or suspicious text without altering or fabricating content."""
    issues: list[str] = []
    suspicious: list[str] = []
    for rx in (_PIPE_IN_TOKEN, _GARBLED_ORDINAL, _GARBLED_MONTH, _GARBLED_DIGIT_O, _GARBLED_MIXED_CASE):
        for m in rx.finditer(text):
            tok = m.group(0)
            if tok not in suspicious:
                suspicious.append(tok)
    if suspicious:
        issues.append(f"garbled_ocr_tokens: {', '.join(suspicious[:6])}")

    if expected_notification_no and is_first_page:
        clean_expected = expected_notification_no.split(" (as printed")[0].strip()
        # Only check concise numeric/slash refs like 41/2026-27, 39/2024-25, 15/2026-27
        if re.fullmatch(r"\d+/\d{4}(?:-\d{2})?", clean_expected):
            compact_text = re.sub(r"\s+", "", text)
            if _NOTIF_HEADER_HINT.search(text) and clean_expected not in compact_text:
                issues.append(f"notification_number_mismatch: expected {clean_expected}")

    notes_lower = manifest_notes.lower()
    if "garbled" in notes_lower or "ocr read" in notes_lower or "misread" in notes_lower:
        issues.append("manifest_flagged_ocr_issue")

    if text_layer == "ocr" and not issues and len(text.strip()) < 40:
        issues.append("low_ocr_text_yield")

    return issues
