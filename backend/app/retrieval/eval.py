"""Retrieval evaluation metrics and runner (PLAN V3).

Evaluates hybrid retrieval independently of answer generation using Hit@K, Recall@K, Precision@K, and MRR.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from pathlib import Path

from pydantic import BaseModel, Field

from .models import Chunk
from .search import Retriever, get_default_retriever


class EvalCase(BaseModel):
    id: str
    question: str
    scheme: str | None = None
    doc_kind: str | None = None
    expected_sources: list[str]
    expected_pages: list[int] = Field(default_factory=list)
    expected_evidence: list[str] = Field(default_factory=list)


class CaseEvalResult(BaseModel):
    case_id: str
    question: str
    scheme: str | None
    hit: bool
    recall_at_k: float
    precision_at_k: float
    reciprocal_rank: float
    matched_rank: int | None = None
    top_sources: list[str] = Field(default_factory=list)


class RetrievalEvalSummary(BaseModel):
    k: int
    total_cases: int
    hit_at_k: float
    recall_at_k: float
    precision_at_k: float
    mrr: float
    by_scheme: dict[str, dict[str, float]] = Field(default_factory=dict)
    cases: list[CaseEvalResult] = Field(default_factory=list)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower()).strip()


def is_relevant_chunk(chunk: Chunk, case: EvalCase) -> bool:
    """True when ``chunk`` matches an expected source, page range (if given), and evidence phrase (if given)."""
    if chunk.source_doc not in case.expected_sources:
        return False
    if case.expected_pages:
        if not any(chunk.page_from <= p <= chunk.page_to for p in case.expected_pages):
            return False
    if case.expected_evidence:
        haystack = _norm(f"{chunk.section_path} {chunk.text}")
        if not any(_norm(ev) in haystack for ev in case.expected_evidence):
            return False
    return True


def load_eval_cases(path: Path) -> list[EvalCase]:
    cases: list[EvalCase] = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            s = line.strip()
            if s:
                cases.append(EvalCase.model_validate(json.loads(s)))
    return cases


def evaluate_retrieval(
    cases: Sequence[EvalCase],
    *,
    retriever: Retriever | None = None,
    k: int = 5,
    use_scheme_filter: bool = True,
) -> RetrievalEvalSummary:
    if k < 1:
        raise ValueError(f"k must be >= 1, got {k}")
    ret = retriever or get_default_retriever()
    results: list[CaseEvalResult] = []

    for case in cases:
        scheme_arg = case.scheme if (use_scheme_filter and case.scheme) else None
        hits = ret.search(case.question, scheme=scheme_arg, k=k)
        rel_flags = [is_relevant_chunk(c, case) for c in hits]
        first_rank = next((idx + 1 for idx, flag in enumerate(rel_flags) if flag), None)

        # Recall@K measured over expected evidence phrases (or expected pages, or binary source hit)
        if case.expected_evidence:
            matched_ev = sum(
                1
                for ev in case.expected_evidence
                if any(
                    chunk.source_doc in case.expected_sources
                    and (
                        not case.expected_pages
                        or any(chunk.page_from <= p <= chunk.page_to for p in case.expected_pages)
                    )
                    and _norm(ev) in _norm(f"{chunk.section_path} {chunk.text}")
                    for chunk in hits
                )
            )
            recall = matched_ev / len(case.expected_evidence)
        elif case.expected_pages:
            matched_pages = sum(
                1
                for p in case.expected_pages
                if any(c.source_doc in case.expected_sources and c.page_from <= p <= c.page_to for c in hits)
            )
            recall = matched_pages / len(case.expected_pages)
        else:
            recall = 1.0 if any(rel_flags) else 0.0

        precision = sum(1 for f in rel_flags if f) / k
        rr = (1.0 / first_rank) if first_rank is not None else 0.0

        results.append(
            CaseEvalResult(
                case_id=case.id,
                question=case.question,
                scheme=case.scheme,
                hit=first_rank is not None,
                recall_at_k=recall,
                precision_at_k=precision,
                reciprocal_rank=rr,
                matched_rank=first_rank,
                top_sources=[f"{c.source_doc}#p{c.page_from}" for c in hits],
            )
        )

    n = len(results) or 1
    by_scheme: dict[str, dict[str, float]] = {}
    groups: dict[str, list[CaseEvalResult]] = {}
    for r in results:
        groups.setdefault(r.scheme or "Unfiltered", []).append(r)
    for sc, grp in sorted(groups.items()):
        gn = len(grp)
        by_scheme[sc] = {
            "count": float(gn),
            "hit_at_k": sum(r.hit for r in grp) / gn,
            "recall_at_k": sum(r.recall_at_k for r in grp) / gn,
            "precision_at_k": sum(r.precision_at_k for r in grp) / gn,
            "mrr": sum(r.reciprocal_rank for r in grp) / gn,
        }

    return RetrievalEvalSummary(
        k=k,
        total_cases=len(results),
        hit_at_k=sum(r.hit for r in results) / n if results else 0.0,
        recall_at_k=sum(r.recall_at_k for r in results) / n if results else 0.0,
        precision_at_k=sum(r.precision_at_k for r in results) / n if results else 0.0,
        mrr=sum(r.reciprocal_rank for r in results) / n if results else 0.0,
        by_scheme=by_scheme,
        cases=results,
    )
