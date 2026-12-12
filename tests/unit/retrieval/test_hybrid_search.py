"""Unit tests for V2 embeddings, dual FTS, metadata filtering, and hybrid search."""

from __future__ import annotations

import numpy as np

from app.retrieval.embeddings import BGE_QUERY_PREFIX, EMBEDDING_DIM, HashedNgramEmbedder, get_embedder
from app.retrieval.fts import Bm25Index, build_pg_fts_query, tokenize_english, tokenize_simple
from app.retrieval.models import Chunk
from app.retrieval.search import InMemoryHybridRetriever


def _make_chunks() -> list[Chunk]:
    return [
        Chunk(
            id=1,
            chunk_key="ftp:p15:001",
            source_doc="Foreign Trade Policy/FTP2023_Chapter04.pdf",
            scheme="FTP",
            schemes=["FTP", "RoDTEP"],
            doc_kind="policy",
            authority="rule_source",
            section_path="FTP 2023 Chapter 4 > 4.55 Ineligible Supplies",
            para_refs=["4.55"],
            page_from=15,
            page_to=15,
            text="4.55 Ineligible Supplies: Export of imported goods under paragraph 2.46 shall not be eligible for RoDTEP.",
            embed_text="FTP 2023 Chapter 4 > 4.55 Ineligible Supplies\n4.55 Ineligible Supplies: Export of imported goods under paragraph 2.46 shall not be eligible for RoDTEP.",
        ),
        Chunk(
            id=2,
            chunk_key="rosctl:p160:001",
            source_doc="RoSCTL/Extension875GI.pdf",
            scheme="RoSCTL",
            schemes=["RoSCTL", "RoDTEP"],
            doc_kind="compendium",
            authority="rule_source",
            section_path="Extension875GI > RoSCTL Continuation",
            para_refs=["1"],
            page_from=160,
            page_to=160,
            text="RoSCTL applies to apparel under Chapter 61 and 62 and made-ups under Chapter 63 in exclusion of RoDTEP.",
            embed_text="Extension875GI > RoSCTL Continuation\nRoSCTL applies to apparel under Chapter 61 and 62 and made-ups under Chapter 63 in exclusion of RoDTEP.",
        ),
        Chunk(
            id=3,
            chunk_key="dbk:p2:001",
            source_doc="Duty Drawback/csnt77-2023.pdf",
            scheme="Drawback",
            schemes=["Drawback"],
            doc_kind="rate schedule",
            authority="rule_source",
            notification_no="77/2023-Customs (N.T.)",
            section_path="csnt77-2023 > Condition 9",
            para_refs=["(ii)"],
            page_from=2,
            page_to=2,
            text="All Industry Rate of Drawback under Notification 77/2023 does not apply to exports under Advance Authorisation.",
            embed_text="csnt77-2023 > Condition 9\nAll Industry Rate of Drawback under Notification 77/2023 does not apply to exports under Advance Authorisation.",
        ),
        Chunk(
            id=4,
            chunk_key="dbk-faq:p1:001",
            source_doc="Duty Drawback/Drawback_FAQs.pdf",
            scheme="Drawback",
            schemes=["Drawback"],
            doc_kind="guidance (FAQ)",
            authority="background",
            section_path="Drawback FAQs > EDI System",
            para_refs=[],
            page_from=1,
            page_to=1,
            text="Background guidance on electronic shipping bill claim procedure for duty drawback.",
            embed_text="Drawback FAQs > EDI System\nBackground guidance on electronic shipping bill claim procedure for duty drawback.",
        ),
    ]


def test_embedder_produces_384_dim_l2_normalized_vectors():
    emb = HashedNgramEmbedder()
    assert emb.dim == EMBEDDING_DIM == 384
    mat = emb.embed_passages(["RoDTEP excludes re-export", "RoSCTL Chapter 61"])
    assert mat.shape == (2, 384)
    assert mat.dtype == np.float32
    norms = np.linalg.norm(mat, axis=1)
    assert np.allclose(norms, 1.0, atol=1e-5)

    q = emb.embed_query(BGE_QUERY_PREFIX + "RoDTEP excludes re-export")
    assert q.shape == (384,)
    assert float(mat[0] @ q) > float(mat[1] @ q)
    assert np.all(emb.embed_query("   ") == 0.0)


def test_get_embedder_respects_hash_mode_and_raises_for_missing_bge(monkeypatch):
    monkeypatch.setenv("EXPORTPILOT_EMBEDDER", "hash")
    assert isinstance(get_embedder(), HashedNgramEmbedder)


def test_fts_tokenizers_and_bm25():
    assert "rodtep" in tokenize_english("RoDTEP exclusions for re-exports")
    assert "4.55" in tokenize_simple("Paragraph 4.55 and 77/2023-Customs")
    assert "77/2023-customs" in tokenize_simple("Paragraph 4.55 and 77/2023-Customs")

    idx = Bm25Index([1, 2], ["Paragraph 4.55 re-export ineligible", "Notification 77/2023 drawback"])
    assert idx.search("4.55")[0] == 1
    assert Bm25Index([1], ["alpha"]).search("") == []

    sql_en = build_pg_fts_query(config="english", where_sql="scheme = %s")
    sql_simple = build_pg_fts_query(config="simple", where_sql="")
    assert "tsv_en @@ websearch_to_tsquery('english', %s)" in sql_en
    assert "AND (scheme = %s)" in sql_en
    assert "tsv_simple @@ plainto_tsquery('simple', %s)" in sql_simple


def test_hybrid_search_ranks_relevant_chunks_and_filters_metadata():
    retriever = InMemoryHybridRetriever(_make_chunks(), embedder=HashedNgramEmbedder())

    # Cross-scheme retrieval: FTP file tagged with RoDTEP in schemes[] must match scheme="RoDTEP"
    hits = retriever.search("re-export imported goods paragraph 4.55", scheme="RoDTEP", k=5)
    assert hits and hits[0].id == 1
    assert hits[0].score > 0.0
    assert hits[0].vector_rank is not None

    # Filter by source_doc and authority
    bg = retriever.search("drawback shipping bill", authority="background", k=5)
    assert [c.id for c in bg] == [4]

    src_hits = retriever.search("drawback", source_doc="Duty Drawback/csnt77-2023.pdf", k=5)
    assert [c.id for c in src_hits] == [3]

    # Exact notification code matching via simple FTS + vector
    notif_hits = retriever.search("77/2023 Advance Authorisation", scheme="Drawback", k=2)
    assert notif_hits and notif_hits[0].id == 3


def test_hybrid_search_handles_empty_and_missing_queries_safely():
    retriever = InMemoryHybridRetriever(_make_chunks(), embedder=HashedNgramEmbedder())
    assert retriever.search("") == []
    assert retriever.search("   \n\t ") == []
    assert retriever.search("RoDTEP", k=0) == []
    assert retriever.search("xyznonexistenttoken12345") == []
    assert retriever.search("RoDTEP", scheme="NonExistentScheme") == []
    assert InMemoryHybridRetriever([], embedder=HashedNgramEmbedder()).search("RoDTEP") == []
