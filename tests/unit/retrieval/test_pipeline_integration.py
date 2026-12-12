"""Integration tests for V2 Postgres adapter, V4/V5 contracts, and V3/V6 CLI harnesses."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import patch

from app.explain import explain
from app.normalise.build import shipment_from_fixture
from app.rates import CsvRateRepository
from app.retrieval.citations import CitationResolver, resolve_citation
from app.retrieval.embeddings import HashedNgramEmbedder
from app.retrieval.models import Chunk
from app.retrieval.search import InMemoryHybridRetriever, PgVectorHybridRetriever, search
from app.rules.engine import evaluate

ROOT = Path(__file__).resolve().parents[3]


class _FakeCursor:
    def __init__(self, rows_by_id: dict[int, tuple]) -> None:
        self._rows_by_id = rows_by_id
        self._last_rows: list[tuple] = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, sql: str, params: tuple | list) -> None:
        if "ORDER BY embedding <=>" in sql:
            self._last_rows = [(1,), (2,)]
        elif "tsv_en @@" in sql:
            self._last_rows = [(2,), (1,)]
        elif "tsv_simple @@" in sql:
            self._last_rows = [(2,)]
        elif "WHERE id = ANY" in sql:
            self._last_rows = [self._rows_by_id[cid] for cid in params[0] if cid in self._rows_by_id]
        elif "WHERE id = %s" in sql:
            row = self._rows_by_id.get(params[0])
            self._last_rows = [row] if row else []

    def fetchall(self) -> list[tuple]:
        return self._last_rows

    def fetchone(self) -> tuple | None:
        return self._last_rows[0] if self._last_rows else None


class _FakeConn:
    def __init__(self, rows_by_id: dict[int, tuple]) -> None:
        self._rows_by_id = rows_by_id

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self._rows_by_id)


def test_pgvector_hybrid_retriever_combines_sql_channels_with_rrf():
    rows = {
        1: (1, "RoDTEP/41_Notification_2026_27.pdf", "RoDTEP", "41/2026-27", 1, 1, "RoDTEP extended."),
        2: (2, "RoSCTL/Extension875GI.pdf", "RoSCTL", "RoSCTL", 160, 160, "RoSCTL excludes RoDTEP for Ch 61."),
    }
    pg = PgVectorHybridRetriever("postgresql://fake/db", embedder=HashedNgramEmbedder())
    with patch.object(pg, "_connect", return_value=_FakeConn(rows)):
        hits = pg.search("RoSCTL excludes RoDTEP", scheme="RoSCTL", k=5)
        assert [c.id for c in hits] == [2, 1]
        assert hits[0].score > hits[1].score
        assert hits[0].vector_rank == 2 and hits[0].fts_en_rank == 1 and hits[0].fts_simple_rank == 1
        assert pg.get_chunk(1) is not None
        assert pg.get_chunk(999) is None
        assert pg.search("   ") == []


def test_top_level_contracts_work_together_on_golden_case(tmp_path):
    chunks = [
        Chunk(
            id=1,
            chunk_key="rosctl:p160:000",
            source_doc="RoSCTL/Extension875GI.pdf",
            scheme="RoSCTL",
            schemes=["RoSCTL", "RoDTEP"],
            section_path="Extension875GI > RoSCTL Continuation",
            para_refs=["1"],
            page_from=160,
            page_to=160,
            text="for apparel/garments (under Chapter 61 and 62) and Made-ups (under Chapter 63) in exclusion of RoDTEP for these Chapters.",
        ),
        Chunk(
            id=2,
            chunk_key="ftp:p15:000",
            source_doc="Foreign Trade Policy/FTP2023_Chapter04.pdf",
            scheme="FTP",
            schemes=["FTP", "RoDTEP"],
            section_path="FTP 2023 Chapter 4 > 4.55",
            para_refs=["4.55"],
            page_from=15,
            page_to=15,
            text="The following categories of exports/ exporters shall not be eligible for rebate under RoDTEP Scheme: i. Export of imported goods covered under paragraph 2.46 of FTP.",
        ),
    ]
    retriever = InMemoryHybridRetriever(chunks, embedder=HashedNgramEmbedder())
    resolver = CitationResolver(chunks, data_dir=ROOT / "data")
    cite = resolve_citation("ROSCTL-EXCLUSIVE", resolver=resolver)
    assert cite.chunk_id == 1

    fx = json.loads((ROOT / "data" / "testset" / "T1" / "shipment.json").read_text(encoding="utf-8"))
    repo = CsvRateRepository(ROOT / "data" / "rates")
    facts = evaluate(shipment_from_fixture(fx), repo, today=resolve_citation_date())

    found = search("Why does RoSCTL exclude RoDTEP for Chapter 61?", scheme="RoDTEP", k=3, retriever=retriever)
    exp = explain("Why does RoSCTL exclude RoDTEP for Chapter 61?", facts, found)
    assert exp.grounded is True
    assert exp.citations and exp.citations[0].chunk_id == 1
    assert "ROSCTL_EXCLUSIVE" in exp.answer


def resolve_citation_date():
    from datetime import date

    return date(2026, 12, 12)


def test_eval_cli_runs_end_to_end_on_synthetic_corpus(tmp_path, monkeypatch):
    chunks_path = tmp_path / "chunks.jsonl"
    chunks = [
        Chunk(
            id=1,
            chunk_key="rosctl:p160:000",
            source_doc="RoSCTL/Extension875GI.pdf",
            scheme="RoSCTL",
            schemes=["RoSCTL", "RoDTEP"],
            section_path="Extension875GI > RoSCTL Continuation",
            page_from=160,
            page_to=160,
            text="for apparel/garments (under Chapter 61 and 62) and Made-ups (under Chapter 63) in exclusion of RoDTEP for these Chapters.",
        )
    ]
    chunks_path.write_text("\n".join(c.model_dump_json() for c in chunks) + "\n", encoding="utf-8")
    qa_path = tmp_path / "qa.jsonl"
    qa_path.write_text(
        json.dumps(
            {
                "id": "Q1",
                "question": "RoSCTL Chapter 61 exclusion of RoDTEP",
                "scheme": "RoDTEP",
                "expected_sources": ["RoSCTL/Extension875GI.pdf"],
                "expected_pages": [160],
                "expected_evidence": ["exclusion of RoDTEP"],
            }
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("EXPORTPILOT_EMBEDDER", "hash")
    sys.path.insert(0, str(ROOT / "scripts"))
    import eval_retrieval  # noqa: E402

    rc = eval_retrieval.main(["--chunks", str(chunks_path), "--eval-file", str(qa_path), "--min-hit", "1.0"])
    assert rc == 0
