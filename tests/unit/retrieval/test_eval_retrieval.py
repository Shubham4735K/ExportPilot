"""Unit tests for V3 retrieval evaluation metrics and dataset loader."""

from __future__ import annotations

import json

import pytest

from app.retrieval.embeddings import HashedNgramEmbedder
from app.retrieval.eval import EvalCase, evaluate_retrieval, is_relevant_chunk, load_eval_cases
from app.retrieval.models import Chunk
from app.retrieval.search import InMemoryHybridRetriever


def test_retrieval_metrics_compute_hit_recall_precision_and_mrr(tmp_path):
    chunks = [
        Chunk(
            id=1,
            chunk_key="a:p1:000",
            source_doc="DocA.pdf",
            scheme="RoDTEP",
            schemes=["RoDTEP"],
            page_from=1,
            page_to=1,
            text="RoDTEP scheme excludes re-exports under para 2.46.",
        ),
        Chunk(
            id=2,
            chunk_key="a:p2:000",
            source_doc="DocA.pdf",
            scheme="RoDTEP",
            schemes=["RoDTEP"],
            page_from=2,
            page_to=2,
            text="RoDTEP Appendix 4RE covers AA, EOU and SEZ exporters.",
        ),
        Chunk(
            id=3,
            chunk_key="b:p5:000",
            source_doc="DocB.pdf",
            scheme="RoSCTL",
            schemes=["RoSCTL"],
            page_from=5,
            page_to=5,
            text="RoSCTL covers apparel under Chapter 61 and 62 in exclusion of RoDTEP.",
        ),
    ]
    eval_path = tmp_path / "qa.jsonl"
    cases_raw = [
        {
            "id": "Q1",
            "question": "RoDTEP re-export para 2.46",
            "scheme": "RoDTEP",
            "expected_sources": ["DocA.pdf"],
            "expected_pages": [1],
            "expected_evidence": ["2.46"],
        },
        {
            "id": "Q2",
            "question": "RoSCTL Chapter 61 exclusion",
            "scheme": "RoSCTL",
            "expected_sources": ["DocB.pdf"],
            "expected_pages": [5],
            "expected_evidence": ["Chapter 61"],
        },
    ]
    eval_path.write_text("\n".join(json.dumps(c) for c in cases_raw) + "\n", encoding="utf-8")

    cases = load_eval_cases(eval_path)
    retriever = InMemoryHybridRetriever(chunks, embedder=HashedNgramEmbedder())
    summary = evaluate_retrieval(cases, retriever=retriever, k=2)
    assert summary.total_cases == 2
    assert summary.hit_at_k == pytest.approx(1.0)
    assert summary.recall_at_k == pytest.approx(1.0)
    assert summary.mrr == pytest.approx(1.0)
    assert summary.precision_at_k == pytest.approx(0.5)
    assert set(summary.by_scheme) == {"RoDTEP", "RoSCTL"}


def test_is_relevant_chunk_requires_source_page_and_evidence():
    chunk = Chunk(
        id=1,
        chunk_key="x:p3:000",
        source_doc="DocX.pdf",
        scheme="Drawback",
        schemes=["Drawback"],
        page_from=3,
        page_to=4,
        text="Drawback does not apply to EOU units.",
    )
    assert is_relevant_chunk(
        chunk,
        EvalCase(id="1", question="q", expected_sources=["DocX.pdf"], expected_pages=[3], expected_evidence=["EOU"]),
    )
    assert not is_relevant_chunk(
        chunk,
        EvalCase(id="2", question="q", expected_sources=["DocX.pdf"], expected_pages=[5], expected_evidence=["EOU"]),
    )
    assert not is_relevant_chunk(
        chunk,
        EvalCase(
            id="3", question="q", expected_sources=["DocX.pdf"], expected_pages=[3], expected_evidence=["missing"]
        ),
    )
