"""Plain data types shared by pdf.py and chunk.py (no PDF dependency, so tests can build them by hand)."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class RawTable:
    rows: list[list[str]]  # first row is treated as the header


Region = list["str | RawTable"]  # one column of a page, top to bottom


@dataclass(frozen=True)
class RawPage:
    page: int  # 1-based PDF page index (the page used by Provenance and citations)
    is_rate: bool  # rate-schedule page: summarised per chapter, not chunked
    regions: list[Region] = field(default_factory=list)  # 1 region, or 2 for a two-column page
