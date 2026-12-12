"""Grounded explanation orchestrator with 1-retry repair and deterministic template fallback (PLAN V5)."""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from typing import Protocol

from app.models import EvaluationResult
from app.retrieval.citations import extract_supporting_quote
from app.retrieval.models import Chunk

from .models import ExplainCitation, Explanation
from .postcheck import extract_cited_chunk_ids, verify_explanation
from .prompts import build_explain_prompt

logger = logging.getLogger(__name__)

LOW_RRF_THRESHOLD = 0.015
_INSUFFICIENT_MSG = (
    "I couldn't find sufficient verified evidence in the loaded notifications to answer this question reliably."
)
_WORD_RE = re.compile(r"[a-z0-9]{3,}")
_QUERY_STOPWORDS = frozenset(
    {
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "how",
        "can",
        "could",
        "does",
        "did",
        "for",
        "from",
        "the",
        "and",
        "are",
        "this",
        "that",
        "with",
        "about",
        "under",
        "into",
        "claim",
        "export",
        "exports",
        "scheme",
        "ship",
        "shipment",
    }
)


class ExplainLLMClient(Protocol):
    """Minimal text-generation interface compatible with SPEC §4.2 LLMClient."""

    def generate_explanation(self, prompt: str) -> str: ...


def _to_explain_citation(chunk: Chunk, *, query: str) -> ExplainCitation:
    return ExplainCitation(
        chunk_id=chunk.id,
        source_doc=chunk.source_doc,
        section_path=chunk.section_path,
        page_from=chunk.page_from,
        excerpt=extract_supporting_quote(chunk.text, query=query),
    )


def _has_sufficient_evidence(
    question: str,
    chunks: Sequence[Chunk],
    min_rrf_score: float,
    *,
    has_facts: bool = False,
) -> bool:
    if not chunks:
        return False
    scores = [c.score for c in chunks]
    # When chunks come from RRF search (scores populated > 0), enforce the RRF threshold.
    if any(s > 0.0 for s in scores) and max(scores) < min_rrf_score:
        return False
    # Ensure meaningful lexical overlap with retrieved chunks
    q_words = set(_WORD_RE.findall(question.lower())) - _QUERY_STOPWORDS
    if q_words:
        text_only = " ".join(c.text for c in chunks).lower()
        combined = " ".join(f"{c.section_path} {c.text}" for c in chunks).lower()
        c_words = set(_WORD_RE.findall(combined))
        if not (q_words & c_words):
            return False
        if not has_facts and len(q_words) >= 4:
            t_words = set(_WORD_RE.findall(text_only))
            if len(q_words & t_words) / len(q_words) < 0.45:
                return False
    return True


def _format_verified_facts(facts: EvaluationResult | None) -> list[str]:
    if facts is None:
        return []
    out: list[str] = []
    for inc in facts.incentives:
        reasons = f" ({', '.join(inc.reason_codes)})" if inc.reason_codes else ""
        amt = f"INR {inc.amount}" if inc.amount is not None else "no amount"
        out.append(f"Line {inc.line_no} {inc.scheme}: {inc.status}{reasons} -> {amt}")
    for f in facts.findings:
        out.append(f"[{f.severity.upper()}] {f.rule_id}: {f.detail}")
    return out


def _collect_assumptions_and_gaps(
    facts: EvaluationResult | None,
    chunks: Sequence[Chunk],
) -> tuple[list[str], list[str]]:
    assumptions: list[str] = []
    missing: list[str] = []
    if facts is not None:
        if facts.rate_date is not None:
            assumptions.append(
                f"Rate applicability evaluated using shipping bill / rate date {facts.rate_date.isoformat()}."
            )
        else:
            missing.append("Shipping bill date is missing; rate applicability cannot be finalized.")
        if facts.totals_partial:
            missing.append("Totals are partial because one or more scheme lines lack a confirmed amount.")
        for inc in facts.incentives:
            if inc.status in ("needs input", "no rate found", "validity must be confirmed"):
                missing.append(
                    f"{inc.scheme} (line {inc.line_no}): {inc.status}"
                    + (f" [{', '.join(inc.reason_codes)}]" if inc.reason_codes else "")
                )
            for w in inc.warnings:
                missing.append(f"{inc.scheme} (line {inc.line_no}): {w}")
    for chunk in chunks:
        if chunk.ocr_review_required:
            missing.append(
                f"Chunk [c:{chunk.id}] ({chunk.source_doc} p.{chunk.page_from}) is flagged for manual OCR review: "
                + "; ".join(chunk.ocr_warnings)
            )
    return assumptions, missing


def templated_explanation(
    question: str,
    facts: EvaluationResult | None,
    chunks: Sequence[Chunk],
    *,
    used_fallback: bool = False,
    rejected_reasons: Sequence[str] = (),
) -> Explanation:
    """Deterministic, strictly grounded explanation built only from ``facts`` and ``chunks``."""
    verified_facts = _format_verified_facts(facts)
    assumptions, missing = _collect_assumptions_and_gaps(facts, chunks)
    top_chunks = list(chunks[:3])

    sections: list[str] = []
    if facts is not None:
        summary_lines = [
            f"Verified evaluation for shipment {facts.shipment_id}"
            + (f" (rate date {facts.rate_date.isoformat()}):" if facts.rate_date else ":")
        ]
        for inc in facts.incentives:
            reasons = f" [{', '.join(inc.reason_codes)}]" if inc.reason_codes else ""
            if inc.status == "eligible" and inc.amount is not None:
                comp_notes = "; ".join(f"{c.name} {c.rate_pct}% ({c.binding} binds)" for c in inc.components)
                summary_lines.append(
                    f"- {inc.scheme} (line {inc.line_no}): eligible, amount INR {inc.amount}"
                    + (f" via {comp_notes}" if comp_notes else "")
                    + "."
                )
            else:
                summary_lines.append(f"- {inc.scheme} (line {inc.line_no}): {inc.status}{reasons}.")
        if facts.findings:
            summary_lines.append("Compliance & mismatch checks:")
            for f in facts.findings[:4]:
                summary_lines.append(f"- [{f.severity}] {f.rule_id}: {f.detail}")
        sections.append("\n".join(summary_lines))

    if top_chunks:
        ev_lines = ["Supporting notification evidence:"]
        for c in top_chunks:
            excerpt = extract_supporting_quote(c.text, query=question)
            # When facts are provided, keep raw chunk filenames/page digits in Explanation.citations rather than
            # prose so every number in the answer strictly comes from the rules engine output (CLAUDE.md rule 8).
            if facts is not None:
                auth = c.authority.replace("_", " ") if c.authority else "reference"
                ev_lines.append(f"- {c.scheme} ({auth}) [c:{c.id}]")
            else:
                ev_lines.append(f'- {c.source_doc} p.{c.page_from}: "{excerpt}" [c:{c.id}]')
        sections.append("\n".join(ev_lines))

    if missing:
        if facts is not None:
            fact_missing = [m for m in missing if not m.startswith("Chunk [c:")]
            has_ocr_warn = any(m.startswith("Chunk [c:") for m in missing)
            prose_missing = fact_missing[:3]
            if has_ocr_warn:
                prose_missing.append("One or more retrieved OCR notifications are flagged for manual OCR review.")
            if prose_missing:
                sections.append("Missing or unconfirmed information:\n" + "\n".join(f"- {m}" for m in prose_missing))
        else:
            sections.append("Missing or unconfirmed information:\n" + "\n".join(f"- {m}" for m in missing[:3]))

    answer = "\n\n".join(sections) if sections else _INSUFFICIENT_MSG
    # Verify our templated answer; if any chunk metadata/warning introduced an unallowed number, sanitize to pure safe summary
    chk = verify_explanation(answer, question=question, facts=facts, chunks=chunks)
    if not chk.passed and facts is not None:
        safe_lines = [
            f"Verified evaluation for shipment {facts.shipment_id}:",
            *[f"- {vf}" for vf in verified_facts],
            "Supporting references: " + ", ".join(f"{c.scheme} [c:{c.id}]" for c in top_chunks),
        ]
        answer = "\n".join(safe_lines)

    cited_ids = set(extract_cited_chunk_ids(answer))
    cited_chunks = [c for c in chunks if c.id in cited_ids] or top_chunks
    citations = [_to_explain_citation(c, query=question) for c in cited_chunks]
    return Explanation(
        answer=answer,
        citations=citations,
        grounded=True,
        verified_facts=verified_facts,
        assumptions=assumptions,
        missing_information=missing,
        used_fallback=used_fallback,
        rejected_reasons=list(rejected_reasons),
    )


def explain(
    question: str,
    facts: EvaluationResult | None,
    chunks: Sequence[Chunk],
    *,
    llm_client: ExplainLLMClient | None = None,
    min_rrf_score: float = LOW_RRF_THRESHOLD,
) -> Explanation:
    """Generate a grounded explanation from engine ``facts`` and retrieved ``chunks`` (PLAN §6.3)."""
    if not question or not question.strip():
        return Explanation(
            answer="Please provide a specific question about your shipment or export incentive rules.",
            citations=[],
            grounded=False,
            missing_information=["Empty question provided."],
        )

    if not _has_sufficient_evidence(question, chunks, min_rrf_score, has_facts=(facts is not None)):
        return Explanation(
            answer=_INSUFFICIENT_MSG,
            citations=[],
            grounded=False,
            verified_facts=_format_verified_facts(facts),
            missing_information=["Retrieved chunks did not meet the relevance threshold for this question."],
        )

    if llm_client is None:
        return templated_explanation(question, facts, chunks)

    rejected: list[str] = []
    repair_hint: str | None = None
    for attempt in range(2):
        prompt = build_explain_prompt(question, facts, chunks, repair_hint=repair_hint)
        candidate = llm_client.generate_explanation(prompt)
        check = verify_explanation(candidate, question=question, facts=facts, chunks=chunks)
        if check.passed:
            cited_set = set(check.cited_chunk_ids)
            cited_chunks = [c for c in chunks if c.id in cited_set]
            assumptions, missing = _collect_assumptions_and_gaps(facts, cited_chunks or chunks[:3])
            return Explanation(
                answer=candidate.strip(),
                citations=[_to_explain_citation(c, query=question) for c in cited_chunks],
                grounded=True,
                verified_facts=_format_verified_facts(facts),
                assumptions=assumptions,
                missing_information=missing,
                used_fallback=False,
                rejected_reasons=rejected,
            )
        reason = f"attempt {attempt + 1}: " + "; ".join(check.violations)
        rejected.append(reason)
        logger.warning("Explain post-check rejected LLM output (%s)", reason)
        repair_hint = "\n".join(f"- {v}" for v in check.violations)

    return templated_explanation(
        question,
        facts,
        chunks,
        used_fallback=True,
        rejected_reasons=rejected,
    )
