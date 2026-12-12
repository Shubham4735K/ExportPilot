"""Post-checks enforcing grounded citations and numbers (CLAUDE.md rule 8, SPEC §6.5, PLAN V5)."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from app.models import EvaluationResult
from app.retrieval.models import Chunk

_CITE_TAG_RE = re.compile(r"\[c:\s*(\d+(?:\s*,\s*\d+)*)\s*\]")
_CITE_STRIP_RE = re.compile(r"\[c:\s*\d+(?:\s*,\s*\d+)*\s*\]")
_NUMBER_RE = re.compile(r"(?<![A-Za-z0-9_])(\d[\d,]*(?:\.\d+)?)")


@dataclass(frozen=True)
class PostCheckResult:
    passed: bool
    violations: list[str] = field(default_factory=list)
    cited_chunk_ids: list[int] = field(default_factory=list)
    disallowed_numbers: list[str] = field(default_factory=list)


def extract_cited_chunk_ids(text: str) -> list[int]:
    """Return ordered unique chunk IDs cited as ``[c:123]`` or ``[c:123, 456]``."""
    ids: list[int] = []
    seen: set[int] = set()
    for match in _CITE_TAG_RE.finditer(text):
        for raw_id in match.group(1).split(","):
            cid = int(raw_id.strip())
            if cid not in seen:
                seen.add(cid)
                ids.append(cid)
    return ids


def _canonical_num(raw: str) -> str:
    clean = raw.replace(",", "")
    try:
        dec = Decimal(clean)
        # Keep both exact string and normalized decimal (so "100000.000" matches "100000" and "100,000")
        norm = format(dec.normalize(), "f")
        if "." in norm:
            norm = norm.rstrip("0").rstrip(".")
        return norm or "0"
    except InvalidOperation:
        return clean


def extract_numbers(text: str) -> set[str]:
    """Extract normalized numbers from text after stripping ``[c:<id>]`` citation markers."""
    cleaned = _CITE_STRIP_RE.sub(" ", text)
    out: set[str] = set()
    for m in _NUMBER_RE.finditer(cleaned):
        raw = m.group(1)
        out.add(raw.replace(",", ""))
        out.add(_canonical_num(raw))
    return out


def allowed_numbers_for(
    question: str,
    facts: EvaluationResult | None,
    chunks: Sequence[Chunk],
) -> set[str]:
    """Numbers permitted in the grounded answer.

    - When ``facts`` is present (CLAUDE.md rule 8), permitted numbers come strictly from ``facts``
      (amounts, rates, caps, quantities, dates, rule IDs, traces, verified citations) plus ``question``.
    - When ``facts`` is None (general policy Q&A without a shipment), permitted numbers come from the
      retrieved ``chunks`` (text + metadata) plus ``question``.
    """
    allowed = extract_numbers(question)
    if facts is not None:
        allowed |= extract_numbers(facts.model_dump_json())
    else:
        for chunk in chunks:
            allowed |= extract_numbers(chunk.text)
            allowed |= extract_numbers(chunk.section_path)
            allowed |= extract_numbers(str(chunk.page_from))
            allowed |= extract_numbers(str(chunk.page_to))
            if chunk.notification_no:
                allowed |= extract_numbers(chunk.notification_no)
            if chunk.notification_date:
                allowed |= extract_numbers(chunk.notification_date)
            if chunk.effective_from:
                allowed |= extract_numbers(chunk.effective_from)
            if chunk.effective_to:
                allowed |= extract_numbers(chunk.effective_to)
    return allowed


def verify_explanation(
    answer: str,
    *,
    question: str,
    facts: EvaluationResult | None,
    chunks: Sequence[Chunk],
    require_citation: bool = True,
) -> PostCheckResult:
    """Validate that ``answer`` cites only provided chunks and introduces no unverified numbers."""
    violations: list[str] = []
    if not answer or not answer.strip():
        return PostCheckResult(passed=False, violations=["empty answer"])

    context_ids = {c.id for c in chunks}
    cited_ids = extract_cited_chunk_ids(answer)

    bad_cites = [cid for cid in cited_ids if cid not in context_ids]
    if bad_cites:
        violations.append(f"cited chunk_id(s) not in retrieved context: {bad_cites}")

    if require_citation and chunks and not cited_ids:
        violations.append("answer must include at least one [c:<id>] citation from retrieved chunks")

    allowed = allowed_numbers_for(question, facts, chunks)
    cleaned = _CITE_STRIP_RE.sub(" ", answer)
    disallowed: list[str] = []
    for m in _NUMBER_RE.finditer(cleaned):
        raw = m.group(1)
        plain = raw.replace(",", "")
        canon = _canonical_num(raw)
        if plain not in allowed and canon not in allowed and raw not in disallowed:
            disallowed.append(raw)

    if disallowed:
        violations.append(f"numbers not present in provided facts/context: {disallowed}")

    return PostCheckResult(
        passed=not violations,
        violations=violations,
        cited_chunk_ids=cited_ids,
        disallowed_numbers=disallowed,
    )
