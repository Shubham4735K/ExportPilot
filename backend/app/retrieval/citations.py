"""Citation resolver & verifier (PLAN V4, §6.3; CLAUDE.md rule 8).

Resolves rule/validity citation keys and retrieved chunks into traceable ``app.models.Citation`` objects,
verifies quotes against actual corpus chunks, and detects missing, invalid, or unsupported citations without
ever fabricating source references or page numbers.
"""

from __future__ import annotations

import csv
import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Literal

from app.config import REPO_ROOT, get_settings
from app.models import Citation

from .models import Chunk
from .search import DEFAULT_CHUNKS_PATH, load_chunks_jsonl

CitationStatus = Literal[
    "verified",
    "verified_ocr_exception",
    "missing_source",
    "page_out_of_range",
    "quote_not_found",
    "unknown_key",
]

# Known text-layer exceptions already verified against the original PDF page image in tests/unit/test_corpus_data.py
TEXT_LAYER_EXCEPTIONS: dict[tuple[str, int], str] = {
    ("RoDTEP/41_Notification_2026_27.pdf", 1): "scanned; OCR garbles dates and the notification number",
    ("Foreign Trade Policy/FTP2023_Chapter04.pdf", 15): "two-column layout interleaves lines",
    ("Foreign Trade Policy/FTP2023_Chapter04.pdf", 16): "two-column layout interleaves lines",
    ("Duty Drawback/csnt77-2023.pdf", 4): "table header cells are extracted out of order",
}


class CitationResolutionError(KeyError):
    """Raised when a requested citation key does not exist in the verified registry."""


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _token_set(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]{2,}", text.lower()))


def _fuzzy_token_overlap(quote: str, chunk_text: str) -> float:
    q_tokens = _token_set(quote)
    if not q_tokens:
        return 0.0
    c_tokens = _token_set(chunk_text)
    return len(q_tokens & c_tokens) / len(q_tokens)


@dataclass(frozen=True)
class CitationVerification:
    valid: bool
    status: CitationStatus
    citation: Citation
    matched_chunk: Chunk | None = None
    supporting_quote: str | None = None
    issues: list[str] = field(default_factory=list)


@lru_cache(maxsize=4)
def _load_keyed_citations(data_dir_str: str) -> dict[str, list[Citation]]:
    """Load verified citations from ``data/rules/rules_candidates.json`` and ``data/rates/scheme_validity.csv``."""
    data_dir = Path(data_dir_str)
    out: dict[str, list[Citation]] = {}

    rules_path = data_dir / "rules" / "rules_candidates.json"
    if rules_path.exists():
        raw = json.loads(rules_path.read_text(encoding="utf-8"))
        for rule in raw.get("rules", []):
            rid = rule.get("id")
            if not rid or not rule.get("verified_by") or not rule.get("verified_on"):
                continue
            cites = [
                Citation(
                    key=rid,
                    source=src["source"],
                    page=int(src["page"]),
                    quote=src["quote"],
                )
                for src in rule.get("sources", [])
                if src.get("source") and src.get("page") and src.get("quote")
            ]
            if cites:
                out[rid] = cites

    validity_path = data_dir / "rates" / "scheme_validity.csv"
    if validity_path.exists():
        with validity_path.open(encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh):
                wid = (row.get("window_id") or "").strip()
                src = (row.get("source") or "").strip()
                page = (row.get("page") or "").strip()
                quote = (row.get("quote") or "").strip()
                if wid and src and page and quote:
                    out[wid] = [Citation(key=wid, source=src, page=int(page), quote=quote)]

    return out


class CitationResolver:
    """Resolves citation keys and retrieved chunks against actual corpus chunks."""

    def __init__(
        self,
        chunks: list[Chunk] | None = None,
        *,
        data_dir: Path | None = None,
    ) -> None:
        settings = get_settings()
        self._data_dir = data_dir or settings.data_dir
        if chunks is None:
            chunks_path = self._data_dir / "processed" / "chunks.jsonl"
            if not chunks_path.exists() and DEFAULT_CHUNKS_PATH.exists():
                chunks_path = DEFAULT_CHUNKS_PATH
            chunks = load_chunks_jsonl(chunks_path)
        self._chunks = list(chunks)
        self._by_id: dict[int, Chunk] = {c.id: c for c in self._chunks}
        self._by_source: dict[str, list[Chunk]] = {}
        for chunk in self._chunks:
            self._by_source.setdefault(chunk.source_doc, []).append(chunk)

    def _find_matching_chunk(self, citation: Citation) -> tuple[Chunk | None, CitationStatus, list[str]]:
        source_chunks = self._by_source.get(citation.source, [])
        if not source_chunks:
            return None, "missing_source", [f"source_doc {citation.source!r} not found in corpus chunks"]

        page_chunks = [c for c in source_chunks if c.page_from <= citation.page <= c.page_to]
        if not page_chunks:
            return (
                None,
                "page_out_of_range",
                [f"page {citation.page} not covered by chunks for {citation.source}"],
            )

        norm_quote = _norm(citation.quote)
        if not norm_quote:
            return None, "quote_not_found", ["citation quote is empty"]

        # 1. Exact normalized substring match on the cited page
        for chunk in page_chunks:
            if norm_quote in _norm(chunk.text):
                return chunk, "verified", []

        # 2. If quote spans adjacent chunks on the same page, check consecutive pairs
        for a, b in zip(page_chunks, page_chunks[1:], strict=False):
            if norm_quote in _norm(a.text + "\n" + b.text):
                return a, "verified", []

        # 3. Known OCR / layout exception verified against page image
        exc_reason = TEXT_LAYER_EXCEPTIONS.get((citation.source, citation.page))
        if exc_reason:
            best = max(page_chunks, key=lambda c: _fuzzy_token_overlap(citation.quote, c.text))
            if _fuzzy_token_overlap(citation.quote, best.text) >= 0.45:
                return best, "verified_ocr_exception", [f"text-layer exception: {exc_reason}"]

        # 4. Also allow high token-overlap match ONLY if OCR review is flagged on the chunk
        for chunk in page_chunks:
            if chunk.ocr_review_required and _fuzzy_token_overlap(citation.quote, chunk.text) >= 0.65:
                return (
                    chunk,
                    "verified_ocr_exception",
                    ["matched across garbled OCR text (flagged for manual OCR review)"],
                )

        return (
            None,
            "quote_not_found",
            [f"quote not found in {citation.source} page {citation.page}"],
        )

    def verify_citation(self, citation: Citation) -> CitationVerification:
        """Verify that ``citation`` points to an actual chunk and supporting quote."""
        if not citation.source or citation.page < 1:
            return CitationVerification(
                valid=False,
                status="missing_source",
                citation=citation,
                issues=["invalid citation metadata: missing source or page < 1"],
            )

        # If chunk_id is already supplied, verify it matches the stated source and page
        if citation.chunk_id is not None:
            claimed = self._by_id.get(citation.chunk_id)
            if claimed is None:
                return CitationVerification(
                    valid=False,
                    status="missing_source",
                    citation=citation,
                    issues=[f"claimed chunk_id={citation.chunk_id} does not exist"],
                )
            if claimed.source_doc != citation.source or not (claimed.page_from <= citation.page <= claimed.page_to):
                return CitationVerification(
                    valid=False,
                    status="page_out_of_range",
                    citation=citation,
                    issues=[
                        f"chunk_id={citation.chunk_id} belongs to {claimed.source_doc} p.{claimed.page_from}-{claimed.page_to}, "
                        f"not {citation.source} p.{citation.page}"
                    ],
                )
            if _norm(citation.quote) and _norm(citation.quote) in _norm(claimed.text):
                return CitationVerification(
                    valid=True,
                    status="verified",
                    citation=citation,
                    matched_chunk=claimed,
                    supporting_quote=citation.quote,
                )

        chunk, status, issues = self._find_matching_chunk(citation)
        if chunk is None:
            return CitationVerification(valid=False, status=status, citation=citation, issues=issues)

        resolved = citation.model_copy(update={"chunk_id": chunk.id})
        return CitationVerification(
            valid=True,
            status=status,
            citation=resolved,
            matched_chunk=chunk,
            supporting_quote=citation.quote,
            issues=issues,
        )

    def resolve_all(self, key: str) -> list[Citation]:
        """Resolve a verified key (e.g. ``RODTEP-VALIDITY`` or ``ROSCTL-W4``) to chunk-linked Citations."""
        registry = _load_keyed_citations(str(self._data_dir))
        cites = registry.get(key)
        if not cites:
            raise CitationResolutionError(f"unknown or unverified citation key: {key!r}")
        resolved: list[Citation] = []
        for cite in cites:
            ver = self.verify_citation(cite)
            resolved.append(ver.citation)
        return resolved

    def resolve(self, key: str) -> Citation:
        """Resolve a citation key to its primary traceable ``Citation`` (PLAN §6.3)."""
        return self.resolve_all(key)[0]

    def resolve_chunk(self, chunk: Chunk, *, query: str | None = None, max_quote_chars: int = 240) -> Citation:
        """Convert a retrieved ``Chunk`` into a traceable ``Citation`` with a verbatim quote from ``chunk.text``."""
        quote = extract_supporting_quote(chunk.text, query=query, max_chars=max_quote_chars)
        para = chunk.para_refs[0] if chunk.para_refs else ""
        key = f"chunk:{chunk.id}" + (f":{para}" if para else "")
        return Citation(
            key=key,
            source=chunk.source_doc,
            page=chunk.page_from,
            quote=quote,
            chunk_id=chunk.id,
        )

    def resolve_chunks(self, chunks: list[Chunk], *, query: str | None = None) -> list[Citation]:
        return [self.resolve_chunk(c, query=query) for c in chunks]


def extract_supporting_quote(text: str, *, query: str | None = None, max_chars: int = 240) -> str:
    """Pick the most relevant verbatim line/sentence from ``text`` without fabricating characters."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return ""
    if query:
        q_tokens = _token_set(query)
        if q_tokens:
            best_line = max(lines, key=lambda ln: (len(q_tokens & _token_set(ln)), len(ln) >= 30))
            if q_tokens & _token_set(best_line):
                return best_line[:max_chars].strip()
    # Fall back to the first substantive line
    for ln in lines:
        if len(ln) >= 25:
            return ln[:max_chars].strip()
    return lines[0][:max_chars].strip()


def resolve_citation(key: str, *, resolver: CitationResolver | None = None) -> Citation:
    """Top-level citation resolver contract (PLAN §6.3): ``resolve_citation(key) -> Citation``."""
    res = resolver or CitationResolver(
        data_dir=REPO_ROOT / "data" if not get_settings().data_dir.exists() else get_settings().data_dir
    )
    return res.resolve(key)
