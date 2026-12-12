"""Corpus chunker (PLAN V1, SPEC §5.2): data/corpus_ocr/*.pdf + data/manifest.csv -> data/processed/chunks.jsonl.

Pipeline per document:
  1. manifest join   every PDF has exactly one data/manifest.csv row (and vice versa), else ManifestError
  2. clean           script filter (Hindi / glyph junk out), running headers/footers out, per column region
  3. segment         lines -> units carrying a section path built from chapter / schedule / paragraph /
                     notification-serial headings; tables become one unit per row
  4. pack            300-500 estimated tokens per chunk (embed_text <= 500), cut preferably at a heading or
                     sentence end, ~15% overlap only when a paragraph continues; a table split across chunks
                     repeats its header row instead; a new chapter/schedule always starts a new chunk
  5. rate summaries  rate-schedule pages give ONE templated summary chunk per (schedule, HS chapter). The text
                     carries no rate or cap: numbers come only from data/rates/*.csv (CLAUDE.md rules 2, 8)

Output is deterministic: same corpus + manifest -> byte-identical file.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from .text import (
    clean_line,
    count_tokens,
    description_words,
    detect_ocr_issues,
    find_furniture,
    furniture_positions,
    is_column_number_row,
    is_schedule_table,
    is_title_line,
    parse_code_heading,
    parse_heading,
    parse_rate_row,
    redact_amendment_rates,
    schemes_mentioned,
    short_label,
)
from .types import RawPage, RawTable

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CORPUS = REPO_ROOT / "data" / "corpus_ocr"
DEFAULT_MANIFEST = REPO_ROOT / "data" / "manifest.csv"
DEFAULT_OUT = REPO_ROOT / "data" / "processed" / "chunks.jsonl"

MIN_TOKENS = 300  # chunk body (text) lower bound, except the last chunk of a chapter/document
MAX_EMBED_TOKENS = 500  # embed_text upper bound (bge-small truncates at 512)
OVERLAP_SHARE = 0.15
MAX_UNIT_TOKENS = 100  # long lines are split into pieces of at most this size
RATE_CSV = {"RoDTEP": "data/rates/rodtep.csv", "RoSCTL": "data/rates/rosctl.csv", "Drawback": "data/rates/drawback.csv"}
_SENTENCE_END = (".", ";", ":", "?", "!")
_NA = {"", "n/a", "na", "none"}


class ManifestError(ValueError):
    pass


# ---------------------------------------------------------------------------------------------- manifest
def _opt(value: str | None) -> str | None:
    value = (value or "").strip()
    return None if value.lower() in _NA else value


@dataclass(frozen=True)
class DocMeta:
    file: str  # path under data/corpus/ (same string as Provenance.source)
    scheme: str
    doc_kind: str
    notification_no: str | None
    notification_date: str | None
    effective_from: str | None
    effective_to: str | None
    text_layer: str
    pages: int
    notes: str = ""

    @classmethod
    def from_row(cls, row: dict[str, str]) -> DocMeta:
        return cls(
            file=row["file"].strip(),
            scheme=row["scheme"].strip(),
            doc_kind=row["doc_kind"].strip(),
            notification_no=_opt(row.get("notification_no")),
            notification_date=_opt(row.get("notification_date")),
            effective_from=_opt(row.get("effective_from")),
            effective_to=_opt(row.get("effective_to")),
            text_layer=row.get("text_layer", "").strip(),
            pages=int(row["pages"]),
            notes=(row.get("notes") or "").strip(),
        )

    @property
    def title(self) -> str:
        stem = re.sub(r"[_+]+", " ", Path(self.file).stem)
        stem = re.sub(r"\s+", " ", stem).strip()
        notif = (self.notification_no or "").split(" (as printed")[0].strip()
        if notif and notif.lower() not in stem.lower():
            return f"{stem} ({notif})"
        return stem

    @property
    def authority(self) -> str:
        """'background' for guidance documents (FAQs, handbooks, explainers), else 'rule_source'."""
        return "background" if self.doc_kind.lower().startswith("guidance") else "rule_source"

    def meta_line(self) -> str:
        parts = [f"Scheme: {self.scheme}", self.doc_kind]
        if self.notification_no:
            dated = f" dated {self.notification_date}" if self.notification_date else ""
            parts.append(f"Notification {self.notification_no.split(' (as printed')[0]}{dated}")
        if self.effective_from:
            parts.append(f"in force {self.effective_from} to {self.effective_to or 'no end date given'}")
        return " | ".join(parts)


def load_manifest(path: Path) -> dict[str, DocMeta]:
    with path.open(newline="", encoding="utf-8") as fh:
        rows = [DocMeta.from_row(r) for r in csv.DictReader(fh)]
    out: dict[str, DocMeta] = {}
    for meta in rows:
        if meta.file in out:
            raise ManifestError(f"duplicate manifest row for {meta.file}")
        out[meta.file] = meta
    return out


def match_corpus(corpus_dir: Path, manifest: dict[str, DocMeta]) -> list[tuple[DocMeta, Path]]:
    """Every PDF under corpus_dir must have a manifest row and every manifest row a PDF."""
    if not corpus_dir.is_dir():
        raise ManifestError(f"{corpus_dir} not found; create it with: python scripts/ocr_corpus.py")
    pdfs = {p.relative_to(corpus_dir).as_posix(): p for p in corpus_dir.rglob("*") if p.suffix.lower() == ".pdf"}
    missing_rows = sorted(set(pdfs) - set(manifest))
    missing_pdfs = sorted(set(manifest) - set(pdfs))
    if missing_rows or missing_pdfs:
        raise ManifestError(f"corpus/manifest mismatch: no manifest row for {missing_rows}; no PDF for {missing_pdfs}")
    return [(manifest[name], pdfs[name]) for name in sorted(pdfs)]


# ------------------------------------------------------------------------------------------------- model
@dataclass(eq=False)
class Node:
    """One heading in the section tree. Mutable label: a chapter's title lines arrive after its heading line.
    Compared by identity, so two 'Chapter 61' headings in different schedules are different sections."""

    level: int  # 0 = document, 1 = chapter/schedule/appendix/annexure/section, 2+ = paragraph or serial
    label: str
    ref: str | None


def labels(path: Sequence[Node]) -> tuple[str, ...]:
    return tuple(node.label for node in path)


@dataclass(frozen=True)
class Unit:
    text: str
    page: int
    tokens: int
    path: tuple[Node, ...]  # document node first
    section: Node  # the level-1 node (or the document): a change forces a new chunk
    starts_block: bool  # heading line or table header: a preferred cut point
    para_ref: str | None
    table_id: int | None = None
    is_header: bool = False
    rate_redacted: bool = False


@dataclass
class Draft:
    units: list[Unit]
    chunk_type: str  # prose | table | rate_table_summary
    path: tuple[Node, ...]
    text: str = ""
    audit_flags: tuple[str, ...] = ()

    @property
    def page_from(self) -> int:
        return min(u.page for u in self.units)

    @property
    def page_to(self) -> int:
        return max(u.page for u in self.units)


@dataclass
class DocStats:
    pages: int = 0
    rate_pages: int = 0
    dropped: Counter[str] = field(default_factory=Counter)
    furniture: int = 0
    rate_page_lines_dropped: int = 0
    rate_rows_outside_rate_pages: int = 0
    rate_tables_dropped: int = 0
    rate_redactions: int = 0
    oversize_units: int = 0
    ocr_flagged: int = 0
    chunks: Counter[str] = field(default_factory=Counter)


@dataclass(frozen=True)
class CleanPage:
    page: int
    is_rate: bool
    regions: list[list[str | RawTable]]


# ------------------------------------------------------------------------------------------------- clean
def _clean_cells(row: list[str], stats: DocStats) -> list[str]:
    out = []
    for cell in row:
        res = clean_line(cell) if cell else None
        if res is not None and res.text is None and res.reason != "empty":
            stats.dropped[res.reason or "?"] += 1
        out.append(res.text if res and res.text else "")
    return out


def clean_pages(raw_pages: Sequence[RawPage], stats: DocStats) -> list[CleanPage]:
    staged: list[tuple[RawPage, list[list[str | RawTable]]]] = []
    for raw in raw_pages:
        regions: list[list[str | RawTable]] = []
        for region in raw.regions:
            items: list[str | RawTable] = []
            for item in region:
                if isinstance(item, RawTable):
                    rows = [_clean_cells(r, stats) for r in item.rows]
                    rows = [r for r in rows if any(r)]
                    if rows:
                        items.append(RawTable(rows))
                    continue
                res = clean_line(item)
                if res.text is None:
                    if res.reason != "empty":
                        stats.dropped[res.reason or "?"] += 1
                    continue
                items.append(res.text)
            regions.append(items)
        staged.append((raw, regions))

    edges = [[it for it in region if isinstance(it, str)] for raw, regs in staged if not raw.is_rate for region in regs]
    furniture = find_furniture(edges)
    out: list[CleanPage] = []
    for raw, regions in staged:
        if raw.is_rate:
            out.append(CleanPage(raw.page, True, regions))
            continue
        new_regions = []
        for region in regions:
            text_idx = [i for i, it in enumerate(region) if isinstance(it, str)]
            drop_pos = furniture_positions([region[i] for i in text_idx], furniture)  # type: ignore[misc]
            drop = {text_idx[p] for p in drop_pos}
            stats.furniture += len(drop)
            new_regions.append([it for i, it in enumerate(region) if i not in drop])
        out.append(CleanPage(raw.page, False, new_regions))
    return out


# --------------------------------------------------------------------------------- rate pages: prose runs
def _is_schedule_line(line: str) -> bool:
    if parse_rate_row(line) or parse_code_heading(line) or is_column_number_row(line):
        return True
    heading = parse_heading(line)
    return heading is not None and heading.level == 1


def rate_page_prose(lines: Sequence[str], min_run: int = 3, min_avg_len: int = 60) -> tuple[list[str], int]:
    """Prose paragraphs on a rate page (e.g. a notification preamble above an amended schedule).

    Keeps runs of >= min_run consecutive non-schedule lines whose average length is >= min_avg_len (wrapped
    goods descriptions in a narrow column are shorter). Returns (prose lines, number of lines dropped).
    """
    prose: list[str] = []
    dropped = 0
    run: list[str] = []

    def close() -> None:
        nonlocal dropped
        if len(run) >= min_run and sum(map(len, run)) / len(run) >= min_avg_len:
            prose.extend(run)
        else:
            dropped += len(run)
        run.clear()

    for line in lines:
        if _is_schedule_line(line):
            close()
            dropped += 1
        else:
            run.append(line)
    close()
    return prose, dropped


# ------------------------------------------------------------------------------------------------ segment
def _split_long(text: str, limit: int = MAX_UNIT_TOKENS) -> list[str]:
    if count_tokens(text) <= limit:
        return [text]
    pieces, cur = [], []
    for word in text.split():
        if cur and count_tokens(" ".join([*cur, word])) > limit:
            pieces.append(" ".join(cur))
            cur = []
        cur.append(word)
    if cur:
        pieces.append(" ".join(cur))
    return pieces


def segment(meta: DocMeta, pages: Sequence[CleanPage], stats: DocStats) -> list[Unit]:
    stack: list[Node] = [Node(0, meta.title, None)]
    units: list[Unit] = []
    title_lines_left = 0  # title lines still expected after a chapter heading
    skip_title_lines = 0  # title lines to drop after a repeated (running) chapter heading
    table_no = 0

    def section() -> Node:
        return stack[1] if len(stack) > 1 and stack[1].level == 1 else stack[0]

    def para_ref() -> str | None:
        return next((node.ref for node in reversed(stack) if node.level >= 2), None)

    schedule_doc = any(cp.is_rate for cp in pages)
    amendment_or_schedule = schedule_doc or ("amendment" in meta.doc_kind.lower())

    def add(text: str, page: int, starts_block: bool) -> None:
        path = tuple(stack)
        cleaned_text = text
        redacted = False
        if amendment_or_schedule:
            cleaned_text, n_red = redact_amendment_rates(text)
            if n_red:
                stats.rate_redactions += n_red
                redacted = True
        for i, piece in enumerate(_split_long(cleaned_text)):
            tok = count_tokens(piece)
            units.append(
                Unit(piece, page, tok, path, section(), starts_block and i == 0, para_ref(), rate_redacted=redacted)
            )

    def is_schedule_row(text: str) -> bool:
        if schedule_doc and parse_rate_row(text) is not None:
            stats.rate_rows_outside_rate_pages += 1
            return True
        return False

    for cp in pages:
        regions = cp.regions
        if cp.is_rate:
            prose, dropped = rate_page_prose([it for it in regions[0] if isinstance(it, str)])
            stats.rate_page_lines_dropped += dropped
            regions = [list(prose)]
        for region in regions:
            for item in region:
                if isinstance(item, RawTable):
                    if schedule_doc and is_schedule_table(item.rows):
                        stats.rate_tables_dropped += 1
                        title_lines_left = skip_title_lines = 0
                        continue
                    rows = [row for row in item.rows if not is_schedule_row(" ".join(row))]
                    if not rows or (len(rows) == 1 and is_column_number_row(" ".join(rows[0]))):
                        if schedule_doc:
                            stats.rate_tables_dropped += 1
                        continue
                    table_no += 1
                    path = tuple(stack)
                    for r, row in enumerate(rows):
                        text = " | ".join(row)
                        tok = count_tokens(text)
                        if tok > MAX_UNIT_TOKENS * 4:
                            stats.oversize_units += 1
                        units.append(Unit(text, cp.page, tok, path, section(), r == 0, para_ref(), table_no, r == 0))
                    title_lines_left = skip_title_lines = 0
                    continue
                if is_schedule_row(item):
                    continue
                if skip_title_lines and is_title_line(item):
                    skip_title_lines -= 1
                    stats.furniture += 1
                    continue
                skip_title_lines = 0
                heading = parse_heading(item)
                if heading is not None and heading.level == 1 and section().ref == heading.ref:
                    # The same chapter heading again (a running header on each page of the chapter): not a new section.
                    stats.furniture += 1
                    skip_title_lines, title_lines_left = 2, 0
                    continue
                if heading is not None:
                    while len(stack) > 1 and stack[-1].level >= heading.level:
                        stack.pop()
                    stack.append(Node(heading.level, heading.label, heading.ref))
                    title_lines_left = 2 if heading.ref.startswith("Chapter") else 0
                    add(item, cp.page, True)
                    continue
                if title_lines_left and is_title_line(item):
                    stack[-1].label = short_label(f"{stack[-1].label} {item}")
                    title_lines_left -= 1
                    add(item, cp.page, False)
                    continue
                title_lines_left = 0
                add(item, cp.page, False)
    return units


# --------------------------------------------------------------------------------------------------- pack
def _tokens(units: Sequence[Unit]) -> int:
    return sum(u.tokens for u in units)


def embed_prefix(meta: DocMeta, path: Sequence[str]) -> str:
    return f"{' > '.join(path)}\n{meta.meta_line()}\n"


def _chunk_tokens(meta: DocMeta, us: Sequence[Unit]) -> int:
    """Exact token count of ``embed_prefix + body`` using the final ``_draft_path`` for ``us``."""
    if not us:
        return 0
    prefix = embed_prefix(meta, labels(_draft_path(us)))
    body = "\n".join(u.text for u in us)
    return count_tokens(prefix + body)


def _best_cut(meta: DocMeta, units: Sequence[Unit], nxt: Unit | None = None) -> int:
    """Index to cut at: <= MAX_EMBED_TOKENS (incl. prefix), preferring a sentence end or block start >= MIN_TOKENS."""
    max_fit = len(units)
    while max_fit > 1 and _chunk_tokens(meta, units[:max_fit]) > MAX_EMBED_TOKENS:
        max_fit -= 1
    for i in range(max_fit, 0, -1):
        if _tokens(units[:i]) < MIN_TOKENS:
            break
        next_starts = units[i].starts_block if i < len(units) else (nxt is not None and nxt.starts_block)
        if next_starts or units[i - 1].text.endswith(_SENTENCE_END) or units[i - 1].table_id is not None:
            return i
    return max_fit


def _carry(head: Sequence[Unit], nxt: Unit | None, headers: dict[int, Unit]) -> list[Unit]:
    """What the next chunk starts with: the table header if a table continues, ~15% overlap if a paragraph
    continues, nothing at a new block."""
    if nxt is None or not head or nxt.starts_block:
        return []
    last = head[-1]
    if nxt.table_id is not None:
        if last.table_id == nxt.table_id and nxt.table_id in headers:
            return [headers[nxt.table_id]]
        return []
    if last.table_id is not None or last.path != nxt.path:
        return []
    limit = OVERLAP_SHARE * _tokens(head)
    carry: list[Unit] = []
    for unit in reversed(head):
        if unit.table_id is not None or _tokens(carry) + unit.tokens > limit:
            break
        carry.insert(0, unit)
    return carry


def _draft_path(us: Sequence[Unit]) -> tuple[Node, ...]:
    paths = list(dict.fromkeys(u.path for u in us))
    non_prefix = [p for p in paths if not any(len(q) > len(p) and q[: len(p)] == p for q in paths)]
    return non_prefix[0] if non_prefix else paths[0]


def pack(
    meta: DocMeta, units: Sequence[Unit], *, redact_rates: bool = False, stats: DocStats | None = None
) -> list[Draft]:
    drafts: list[Draft] = []
    headers: dict[int, Unit] = {}
    cur: list[Unit] = []

    def emit(us: list[Unit]) -> None:
        if not us:
            return
        rows = [u for u in us if u.table_id is not None and not u.is_header]
        kind = "table" if rows and all(u.table_id is not None for u in us) else "prose"
        flags = ("rate_cap_redacted_from_amendment_prose",) if any(u.rate_redacted for u in us) else ()
        drafts.append(Draft(list(us), kind, _draft_path(us), audit_flags=flags))

    for unit in units:
        if unit.is_header and unit.table_id is not None:
            headers[unit.table_id] = unit
        if cur and (
            unit.section != cur[0].section
            or (unit.table_id is not None) != (cur[-1].table_id is not None)
            or (unit.table_id is not None and cur[-1].table_id is not None and unit.table_id != cur[-1].table_id)
            or (unit.starts_block and _tokens(cur) >= MIN_TOKENS)
        ):
            emit(cur)
            cur = []
        while (len(cur) > 1 or (cur and not cur[0].is_header)) and _chunk_tokens(meta, [*cur, unit]) > MAX_EMBED_TOKENS:
            cut = _best_cut(meta, cur, unit)
            head, tail = cur[:cut], cur[cut:]
            emit(head)
            nxt = tail[0] if tail else unit
            carry = _carry(head, nxt, headers)
            cur = carry + tail
            if carry and _chunk_tokens(meta, [*cur, unit]) > MAX_EMBED_TOKENS:
                cur = list(tail)  # overlap does not fit: drop it rather than exceed the budget
        cur.append(unit)
    emit(cur)
    for d in drafts:
        d.text = "\n".join(u.text for u in d.units)
        if redact_rates and d.chunk_type == "prose":
            redacted, n_red = redact_amendment_rates(d.text)
            if n_red:
                d.text = redacted
                if stats is not None:
                    stats.rate_redactions += n_red
                if "rate_cap_redacted_from_amendment_prose" not in d.audit_flags:
                    d.audit_flags = (*d.audit_flags, "rate_cap_redacted_from_amendment_prose")
    return drafts


# ------------------------------------------------------------------------------------------ rate summaries
@dataclass
class _RateGroup:
    schedule: str
    chapter: str
    chapter_title: str | None = None
    pages: set[int] = field(default_factory=set)
    codes: list[str] = field(default_factory=list)
    headings: list[str] = field(default_factory=list)  # goods descriptions of tariff headings (no digits)
    row_descs: list[str] = field(default_factory=list)


def _schedule_label(line: str) -> str | None:
    """'Schedule 1 Rates of State taxes and levies', 'Appendix 4R RoDTEP Schedule for DTA Exports', 'Annexure A',
    or the bare 'Schedule' / 'Table' captions of 77/2023. The title stops before its first number (dates and
    notification numbers are already in the manifest metadata)."""
    if line.strip() in ("Schedule", "SCHEDULE", "Table", "TABLE"):
        return line.strip().title()
    heading = parse_heading(line)
    if heading is None or heading.level != 1 or heading.ref.startswith(("Chapter", "Section")):
        return None
    words = []
    for word in heading.title.split():
        if any(ch.isdigit() for ch in word):
            break
        words.append(word)
    title = re.sub(r"\s*\b(w\.?e\.?f\.?|notified.*)$", "", " ".join(words), flags=re.IGNORECASE).strip(" -–—:,")
    return short_label(f"{heading.ref} {title}".strip())


def rate_groups(meta: DocMeta, pages: Sequence[CleanPage]) -> list[_RateGroup]:
    groups: dict[tuple[str, str], _RateGroup] = {}
    schedule = "Schedule"
    chapter_titles: dict[tuple[str, str], str] = {}
    pending_chapter: str | None = None
    for cp in pages:
        if not cp.is_rate:
            continue
        for line in (it for it in cp.regions[0] if isinstance(it, str)):
            if (label := _schedule_label(line)) is not None:
                schedule = label
                pending_chapter = None
                continue
            heading = parse_heading(line)
            if heading and heading.ref and heading.ref.startswith("Chapter"):
                pending_chapter = heading.ref.split()[1].zfill(2)
                continue
            if pending_chapter and line.isupper() and not any(ch.isdigit() for ch in line):
                chapter_titles.setdefault((schedule, pending_chapter), short_label(line.title(), 70))
                pending_chapter = None
                continue
            pending_chapter = None
            row = parse_rate_row(line)
            code_heading = parse_code_heading(line) if row is None else None
            code = row.code if row else (code_heading[0] if code_heading else None)
            if code is None:
                continue
            key = (schedule, code[:2])
            group = groups.setdefault(key, _RateGroup(schedule, code[:2]))
            group.pages.add(cp.page)
            if row is not None:
                group.codes.append(code)
                desc = description_words(row.rest)
                if desc and len(group.row_descs) < 6:
                    group.row_descs.append(short_label(desc, 60))
            elif code_heading and len(group.headings) < 6:
                desc = description_words(code_heading[1])
                if desc:
                    group.headings.append(short_label(desc, 60))
    for key, group in groups.items():
        group.chapter_title = chapter_titles.get(key)
    return [g for g in groups.values() if g.codes]


def summary_text(meta: DocMeta, g: _RateGroup, budget: int) -> str:
    pages = sorted(g.pages)
    title = f" ({g.chapter_title})" if g.chapter_title else ""
    goods = "; ".join(dict.fromkeys(g.headings or g.row_descs))
    csv_path = RATE_CSV.get(meta.scheme, "data/rates/")
    head = [
        f"Rate table summary: {g.schedule}, HS chapter {g.chapter}{title}.",
        f"Source: {meta.title}.",
        f"{len(g.codes)} tariff lines, tariff items {min(g.codes)} to {max(g.codes)}, on PDF pages {pages[0]} to {pages[-1]}.",
    ]
    if goods:
        head.append(f"Goods include: {goods}.")
    tail = (
        f"Rates and caps are not stated in this text. The rules engine reads verified rows only from {csv_path}; "
        "a tariff line that is not there gets no amount."
    )
    headings = sorted({c[:4] for c in g.codes})

    def render(listed: list[str]) -> str:
        more = f" and {len(headings) - len(listed)} more" if len(listed) < len(headings) else ""
        return "\n".join([*head, f"Tariff headings: {', '.join(listed)}{more}.", tail])

    listed: list[str] = []
    for h in headings:
        if count_tokens(render([*listed, h])) > budget:
            break
        listed.append(h)
    return render(listed)


def summarise(meta: DocMeta, pages: Sequence[CleanPage]) -> list[Draft]:
    drafts = []
    for g in rate_groups(meta, pages):
        doc = Node(0, meta.title, None)
        schedule = Node(1, g.schedule, g.schedule)
        path = (doc, schedule, Node(2, f"HS chapter {g.chapter}", g.chapter))
        budget = MAX_EMBED_TOKENS - count_tokens(embed_prefix(meta, labels(path))) - 2
        text = summary_text(meta, g, budget)
        pages_sorted = sorted(g.pages)
        units = [
            Unit("", pages_sorted[0], 0, path, schedule, True, None),
            Unit("", pages_sorted[-1], 0, path, schedule, False, None),
        ]
        drafts.append(Draft(units, "rate_table_summary", path, text))
    return drafts


# ------------------------------------------------------------------------------------------------ records
CHUNK_FIELDS = (
    "id", "chunk_key", "source_doc", "scheme", "schemes", "doc_kind", "authority", "notification_no",
    "notification_date", "effective_from", "effective_to", "section_path", "para_refs", "page_from", "page_to",
    "chunk_type", "text", "embed_text", "n_tokens", "text_layer", "ocr_review_required", "ocr_warnings",
    "audit_flags", "content_sha256",
)  # fmt: skip


def _slug(source: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", source.lower()).strip("-")


def to_record(meta: DocMeta, draft: Draft, seq: int) -> dict:
    section_path = " > ".join(labels(draft.path))
    embed_text = embed_prefix(meta, labels(draft.path)) + draft.text
    # The manifest scheme first, then any scheme the text names: FTP 4.54-4.59 is RoDTEP law in an "FTP" file,
    # and search(scheme="RoDTEP") must find it. Summaries are tagged with their own scheme only.
    mentioned = set() if draft.chunk_type == "rate_table_summary" else schemes_mentioned(draft.text)
    schemes = [meta.scheme, *sorted(mentioned - {meta.scheme})]
    para_refs = list(dict.fromkeys(u.para_ref for u in draft.units if u.para_ref))
    ocr_warnings = (
        []
        if draft.chunk_type == "rate_table_summary"
        else detect_ocr_issues(
            draft.text,
            expected_notification_no=meta.notification_no,
            text_layer=meta.text_layer,
            manifest_notes=meta.notes,
            is_first_page=(draft.page_from == 1 and seq == 0),
        )
    )
    record = {
        "id": 0,
        "chunk_key": f"{_slug(meta.file)}:p{draft.page_from}:{seq:03d}",
        "source_doc": meta.file,
        "scheme": meta.scheme,
        "schemes": schemes,
        "doc_kind": meta.doc_kind,
        "authority": meta.authority,
        "notification_no": meta.notification_no,
        "notification_date": meta.notification_date,
        "effective_from": meta.effective_from,
        "effective_to": meta.effective_to,
        "section_path": section_path,
        "para_refs": para_refs,
        "page_from": draft.page_from,
        "page_to": draft.page_to,
        "chunk_type": draft.chunk_type,
        "text": draft.text,
        "embed_text": embed_text,
        "n_tokens": count_tokens(embed_text),
        "text_layer": meta.text_layer,
        "ocr_review_required": bool(ocr_warnings),
        "ocr_warnings": ocr_warnings,
        "audit_flags": list(draft.audit_flags),
        "content_sha256": hashlib.sha256(draft.text.encode("utf-8")).hexdigest(),
    }
    assert tuple(record) == CHUNK_FIELDS
    return record


def chunk_document(meta: DocMeta, raw_pages: Sequence[RawPage]) -> tuple[list[dict], DocStats]:
    stats = DocStats(pages=len(raw_pages), rate_pages=sum(p.is_rate for p in raw_pages))
    pages = clean_pages(raw_pages, stats)
    redact_rates = any(cp.is_rate for cp in pages) or ("amendment" in meta.doc_kind.lower())
    drafts = pack(meta, segment(meta, pages, stats), redact_rates=redact_rates, stats=stats) + summarise(meta, pages)
    drafts = [d for d in drafts if d.text.strip()]
    order = {"prose": 0, "table": 0, "rate_table_summary": 1}
    drafts = sorted(enumerate(drafts), key=lambda e: (e[1].page_from, order[e[1].chunk_type], e[0]))
    records = []
    for seq, (_, draft) in enumerate(drafts):
        rec = to_record(meta, draft, seq)
        records.append(rec)
        stats.chunks[draft.chunk_type] += 1
        if rec["ocr_review_required"]:
            stats.ocr_flagged += 1
    return records, stats


def number_records(records: Iterable[dict]) -> list[dict]:
    out = []
    for i, record in enumerate(records, start=1):
        out.append({**record, "id": i})
    return out


def to_jsonl(records: Sequence[dict]) -> str:
    return "".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in records)


# ---------------------------------------------------------------------------------------------------- CLI
def build(corpus_dir: Path, manifest_path: Path, log=print) -> list[dict]:
    from .pdf import read_pdf  # imported here so the pure parts never need pdfplumber

    docs = match_corpus(corpus_dir, load_manifest(manifest_path))
    records: list[dict] = []
    for meta, pdf in docs:
        raw = read_pdf(pdf)
        if len(raw) != meta.pages:
            raise ManifestError(f"{meta.file}: manifest says {meta.pages} pages, PDF has {len(raw)}")
        recs, stats = chunk_document(meta, raw)
        records.extend(recs)
        dropped = ", ".join(f"{k} {v}" for k, v in sorted(stats.dropped.items())) or "none"
        log(
            f"{meta.file}: {stats.pages}p ({stats.rate_pages} rate) -> "
            + ", ".join(f"{k} {v}" for k, v in sorted(stats.chunks.items()))
            + f" | dropped lines: {dropped}; furniture {stats.furniture}; rate-page lines {stats.rate_page_lines_dropped}"
            + f"; rate rows elsewhere {stats.rate_rows_outside_rate_pages}"
            + (f"; rate tables dropped {stats.rate_tables_dropped}" if stats.rate_tables_dropped else "")
            + (f"; rate redactions {stats.rate_redactions}" if stats.rate_redactions else "")
            + (f"; OVERSIZE table rows {stats.oversize_units}" if stats.oversize_units else "")
            + (f"; OCR REVIEW FLAGGED {stats.ocr_flagged}" if stats.ocr_flagged else "")
        )
    return number_records(records)


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    ap.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--check", action="store_true", help="exit 1 if --out differs from a fresh build")
    args = ap.parse_args(argv)
    try:
        records = build(args.corpus, args.manifest)
    except ManifestError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    content = to_jsonl(records)
    over = [r["chunk_key"] for r in records if r["n_tokens"] > MAX_EMBED_TOKENS]
    by_type = Counter(r["chunk_type"] for r in records)
    print(f"\n{len(records)} chunks ({dict(sorted(by_type.items()))}); over {MAX_EMBED_TOKENS} tokens: {len(over)}")
    if args.check:
        current = args.out.read_text(encoding="utf-8") if args.out.exists() else None
        if current != content:
            print(f"STALE: {args.out} differs from a fresh build; rerun without --check", file=sys.stderr)
            return 1
        print(f"OK: {args.out} is up to date")
        return 0
    args.out.parent.mkdir(parents=True, exist_ok=True)
    tmp = args.out.with_name(args.out.name + ".part")
    tmp.write_text(content, encoding="utf-8", newline="\n")
    tmp.replace(args.out)
    print(f"wrote {args.out}")
    return 0
