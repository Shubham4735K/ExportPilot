"""Grounded prompt builders for V5 explainability (CLAUDE.md rules 1, 8; SPEC §6.5)."""

from __future__ import annotations

from collections.abc import Sequence

from app.models import EvaluationResult
from app.retrieval.models import Chunk

SYSTEM_PROMPT = """You are ExportPilot's compliance and export-incentive explainer.

STRICT GROUNDING RULES:
1. Never decide eligibility, compute amounts, or state rates/caps from memory. Use ONLY the verified engine facts and retrieved corpus chunks provided below.
2. Every numeric value, rate, cap, amount, date, or quantity in your answer MUST appear in the provided engine facts (or in the retrieved chunks when no shipment evaluation is provided). Do NOT invent, estimate, or extrapolate numbers.
3. Cite supporting chunks inline using [c:<chunk_id>] (for example, [c:12]). Only cite chunk IDs listed in the context.
4. Clearly distinguish:
   - Verified facts (from the rules engine and cited notifications)
   - Assumptions (e.g. shipping bill date, declared authorisations, or scope conditions)
   - Missing or unverified information (e.g. partial totals, missing FOB/quantity, OCR review warnings, or gaps in the loaded corpus)
5. If the retrieved evidence is insufficient to answer the question, state explicitly that the answer cannot be verified from the loaded notifications."""


def _format_facts(facts: EvaluationResult | None) -> str:
    if facts is None:
        return "No shipment evaluation provided (policy/general question)."

    lines = [
        f"Shipment ID: {facts.shipment_id}",
        f"Rate Date: {facts.rate_date.isoformat() if facts.rate_date else 'missing'}",
        f"Engine Version: {facts.engine_version}",
        f"Totals (INR): RoSCTL={facts.totals.RoSCTL}, RoDTEP={facts.totals.RoDTEP}, Drawback={facts.totals.Drawback}, Total={facts.totals.total} (partial={facts.totals_partial})",
    ]
    if facts.findings:
        lines.append("Findings:")
        for f in facts.findings:
            cite_keys = ", ".join(c.key for c in f.citations) or "none"
            lines.append(f"  - [{f.severity}] {f.rule_id}: {f.title} | {f.detail} (cites: {cite_keys})")
    else:
        lines.append("Findings: none")

    lines.append("Incentive Lines:")
    for inc in facts.incentives:
        reasons = ", ".join(inc.reason_codes) if inc.reason_codes else "none"
        comp_desc = "; ".join(
            f"{c.name}: row={c.rate_row_id}, rate={c.rate_pct}%, cap={c.cap_per_unit}/{c.uqc}, amount={c.amount} ({c.binding})"
            for c in inc.components
        )
        lines.append(
            f"  - Line {inc.line_no} | {inc.scheme} | HS={inc.hs_code} | status={inc.status} | "
            f"basis={inc.basis} | amount={inc.amount} | binding={inc.binding} | reasons=[{reasons}]"
            + (f" | components=[{comp_desc}]" if comp_desc else "")
            + (f" | trace={' -> '.join(inc.trace)}" if inc.trace else "")
            + (f" | warnings={inc.warnings}" if inc.warnings else "")
        )
    return "\n".join(lines)


def _format_chunks(chunks: Sequence[Chunk]) -> str:
    if not chunks:
        return "No corpus chunks retrieved."
    parts: list[str] = []
    for chunk in chunks:
        header = (
            f"[c:{chunk.id}] source={chunk.source_doc} | scheme={chunk.scheme} | "
            f"pages={chunk.page_from}-{chunk.page_to} | authority={chunk.authority} | "
            f"section={chunk.section_path}"
        )
        if chunk.ocr_review_required:
            header += f" | OCR_WARNING={'; '.join(chunk.ocr_warnings)}"
        parts.append(f"{header}\n{chunk.text}")
    return "\n\n---\n\n".join(parts)


def build_explain_prompt(
    question: str,
    facts: EvaluationResult | None,
    chunks: Sequence[Chunk],
    *,
    repair_hint: str | None = None,
) -> str:
    sections = [
        SYSTEM_PROMPT,
        f"QUESTION:\n{question.strip()}",
        f"VERIFIED ENGINE FACTS:\n{_format_facts(facts)}",
        f"RETRIEVED CORPUS CHUNKS:\n{_format_chunks(chunks)}",
    ]
    if repair_hint:
        sections.append(
            "PREVIOUS DRAFT FAILED GROUNDING POST-CHECK. FIX ALL VIOLATIONS BELOW AND TRY AGAIN:\n" + repair_hint
        )
    sections.append(
        "Provide a concise, accurate, grounded answer with inline [c:<id>] citations, "
        "distinguishing verified facts, assumptions, and any missing information."
    )
    return "\n\n".join(sections)
