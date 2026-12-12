"""Unit tests for V4 citation resolver & verifier."""

from __future__ import annotations

import pytest

from app.models import Citation
from app.retrieval.citations import CitationResolutionError, CitationResolver
from app.retrieval.models import Chunk


def _chunks() -> list[Chunk]:
    return [
        Chunk(
            id=11,
            chunk_key="ftp:p15:001",
            source_doc="Foreign Trade Policy/FTP2023_Chapter04.pdf",
            scheme="FTP",
            schemes=["FTP", "RoDTEP"],
            section_path="FTP 2023 Chapter 4 > 4.55",
            para_refs=["4.55"],
            page_from=15,
            page_to=15,
            text=(
                "4.55 Ineligible Supplies: The following categories of exports/ exporters shall not be eligible for "
                "rebate under RoDTEP Scheme: i. Export of imported goods covered under paragraph 2.46 of FTP."
            ),
        ),
        Chunk(
            id=22,
            chunk_key="rodtep-41:p1:000",
            source_doc="RoDTEP/41_Notification_2026_27.pdf",
            scheme="RoDTEP",
            schemes=["RoDTEP"],
            section_path="41 Notification 2026 27 (41/2026-27)",
            para_refs=["2"],
            page_from=1,
            page_to=1,
            ocr_review_required=True,
            ocr_warnings=["garbled_ocr_tokens: tZOZe, 3oSSeptem, 3l't"],
            text=(
                "Notification No: I tZOZe-Zl\n"
                "the Remission of Duties and Taxes on Exported Products (RoDTEP) Scheme shall continue "
                "up to 3l't December 2026 and shall be available for exports made by DTA, AA, SEZ, EOU."
            ),
        ),
    ]


def test_verify_valid_citation_populates_chunk_id():
    resolver = CitationResolver(_chunks())
    cite = Citation(
        key="RODTEP-INELIGIBLE",
        source="Foreign Trade Policy/FTP2023_Chapter04.pdf",
        page=15,
        quote="Export of imported goods covered under paragraph 2.46 of FTP.",
    )
    ver = resolver.verify_citation(cite)
    assert ver.valid is True
    assert ver.status == "verified"
    assert ver.citation.chunk_id == 11
    assert ver.matched_chunk is not None and ver.matched_chunk.id == 11


def test_verify_detects_missing_source_bad_page_and_unsupported_quote():
    resolver = CitationResolver(_chunks())

    missing_src = Citation(key="BAD-1", source="RoDTEP/Fake.pdf", page=1, quote="Fake quote")
    v1 = resolver.verify_citation(missing_src)
    assert v1.valid is False and v1.status == "missing_source" and v1.citation.chunk_id is None

    bad_page = Citation(
        key="BAD-2",
        source="Foreign Trade Policy/FTP2023_Chapter04.pdf",
        page=99,
        quote="Export of imported goods",
    )
    v2 = resolver.verify_citation(bad_page)
    assert v2.valid is False and v2.status == "page_out_of_range" and v2.citation.chunk_id is None

    fake_quote = Citation(
        key="BAD-3",
        source="Foreign Trade Policy/FTP2023_Chapter04.pdf",
        page=15,
        quote="Completely fabricated sentence that is not in the document at all.",
    )
    v3 = resolver.verify_citation(fake_quote)
    assert v3.valid is False and v3.status == "quote_not_found" and v3.citation.chunk_id is None

    mismatched_id = Citation(
        key="BAD-4",
        source="Foreign Trade Policy/FTP2023_Chapter04.pdf",
        page=15,
        quote="Export of imported goods",
        chunk_id=22,
    )
    v4 = resolver.verify_citation(mismatched_id)
    assert v4.valid is False and v4.status == "page_out_of_range"


def test_verify_handles_documented_ocr_exception():
    resolver = CitationResolver(_chunks())
    cite = Citation(
        key="RODTEP-VALIDITY",
        source="RoDTEP/41_Notification_2026_27.pdf",
        page=1,
        quote="the Remission of Duties and Taxes on Exported Products (RoDTEP) Scheme shall continue up to 31st December 2026",
    )
    ver = resolver.verify_citation(cite)
    assert ver.valid is True
    assert ver.status == "verified_ocr_exception"
    assert ver.citation.chunk_id == 22


def test_resolve_chunks_and_unknown_key():
    resolver = CitationResolver(_chunks())
    cites = resolver.resolve_chunks([_chunks()[0]], query="paragraph 2.46 re-export")
    assert len(cites) == 1
    assert cites[0].chunk_id == 11
    assert cites[0].page == 15
    assert "2.46" in cites[0].quote

    with pytest.raises(CitationResolutionError):
        resolver.resolve("NON_EXISTENT_RULE_KEY")
