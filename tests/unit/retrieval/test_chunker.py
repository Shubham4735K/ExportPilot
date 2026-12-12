"""Unit tests for the corpus chunker (PLAN V1). All inputs are SYNTHETIC: made-up text, tariff codes in the
unused HS chapter 99 and rates such as "7.77%"; none of them comes from the corpus.
"""

from __future__ import annotations

import re

import pytest
from ingest.chunk import (
    MAX_EMBED_TOKENS,
    MIN_TOKENS,
    DocMeta,
    ManifestError,
    chunk_document,
    load_manifest,
    match_corpus,
    number_records,
    rate_page_prose,
    to_jsonl,
)
from ingest.text import (
    clean_line,
    count_tokens,
    description_words,
    find_furniture,
    find_gutter,
    furniture_positions,
    parse_heading,
    parse_rate_row,
    rate_page_flags,
    schemes_mentioned,
)
from ingest.types import RawPage, RawTable

SYNTHETIC_RATES = ("7.77%", "88.8", "6.66%", "55.5")  # must never appear in any chunk


def meta(scheme: str = "FTP", **kw) -> DocMeta:
    base = dict(
        file="Synthetic/Policy.pdf", scheme=scheme, doc_kind="policy", notification_no="SYN/2099",
        notification_date="2099-01-01", effective_from="2099-01-02", effective_to=None, text_layer="native", pages=9,
    )  # fmt: skip
    base.update(kw)
    return DocMeta(**base)


def sentences(prefix: str, n: int) -> list[str]:
    """n synthetic prose lines of ~12 estimated tokens each, every line ending a sentence."""
    return [f"{prefix} line {i} states a synthetic export rule for testing." for i in range(n)]


def page(n: int, *regions: list, rate: bool = False) -> RawPage:
    return RawPage(page=n, is_rate=rate, regions=[list(r) for r in regions])


def build(m: DocMeta, pages: list[RawPage]) -> list[dict]:
    records, _ = chunk_document(m, pages)
    return number_records(records)


# ------------------------------------------------------------------------------------------------ tokens
def test_count_tokens_is_deterministic_and_pessimistic_for_numbers():
    assert count_tokens("") == 0
    assert count_tokens("the scheme") == 2
    assert count_tokens("99887766") == 4  # digit runs count one token per two digits
    assert count_tokens("remission") == 2  # long words count more than one piece
    assert count_tokens("a, b.") == 4


# ------------------------------------------------------------------------------------------- clean lines
def test_clean_line_keeps_english_and_strips_artifacts():
    assert clean_line("  Export of   goods (cid:3) �under the Scheme ").text == "Export of goods under the Scheme"


@pytest.mark.parametrize(
    ("line", "reason"),
    [
        ("रजिस्ट्री सं डी", "hindi"),  # Devanagari
        (" ", "glyph_junk"),  # private-use glyphs
        ("jftLVªh laö Mhö ,yö&", "glyph_junk"),  # legacy Hindi font read as Latin-1
        ("   ", "empty"),
    ],
)
def test_clean_line_drops_hindi_and_junk(line, reason):
    res = clean_line(line)
    assert res.text is None and res.reason == reason


# ---------------------------------------------------------------------------------------- page furniture
def test_running_header_and_page_number_are_furniture_body_is_not():
    pages = [["SYNTHETIC GAZETTE HEADER", f"Body text unique to page {i}.", f"{i}"] for i in range(1, 7)]
    furniture = find_furniture(pages)
    assert "synthetic gazette header" in furniture
    assert furniture_positions(pages[0], furniture) == {0, 2}


def test_no_furniture_in_short_documents():
    assert find_furniture([["Header", "Body"], ["Header", "Other"]]) == set()


# ------------------------------------------------------------------------------------------------ columns
def _words(columns: list[tuple[float, float]], per_column: int = 40) -> list[tuple[float, float]]:
    spans = []
    for left, right in columns:
        for i in range(per_column):
            x0 = left + (i % 4) * (right - left) / 4
            spans.append((x0, x0 + (right - left) / 5))
    return spans


def test_two_column_page_has_a_gutter():
    gutter = find_gutter(_words([(40, 290), (320, 570)]), 0, 612)
    assert gutter is not None and 290 <= gutter <= 320


def test_single_column_page_has_no_gutter():
    spans = [(40.0, 570.0)] * 30 + _words([(40, 570)])
    assert find_gutter(spans, 0, 612) is None


# ------------------------------------------------------------------------------------------------ headings
@pytest.mark.parametrize(
    ("line", "level", "ref"),
    [
        ("Chapter 4", 1, "Chapter 4"),
        ("CHAPTER – 61", 1, "Chapter 61"),
        ("“CHAPTER-3", 1, "Chapter 3"),
        ("Schedule 1: Rates of synthetic levies", 1, "Schedule 1"),
        ("Appendix 4R - Synthetic Schedule for Exports", 1, "Appendix 4R"),
        ("Annexure-A", 1, "Annexure A"),
        ("4.55 Ineligible Supplies under the Scheme", 2, "4.55"),
        ("2.2.1 At any time before the submission", 3, "2.2.1"),
        ("(7) The rates of drawback specified", 2, "(7)"),
        ("10. What is the action required", 2, "10"),
    ],
)
def test_headings(line, level, ref):
    heading = parse_heading(line)
    assert heading is not None and (heading.level, heading.ref) == (level, ref)


@pytest.mark.parametrize(
    "line",
    [
        "Appendix 4RE (for AA/SEZ/EOU units) at the DGFT",  # wrapped sentence, not a heading
        "Schedule 2 of ITC (HS).",
        "30.09.2026 is the date of the synthetic notice",  # a date, not paragraph 30.09
        "2.5% of FOB value",  # a decimal
        "(1) (2) (3) (4) (5)",  # schedule column numbers
        "the scheme continues",
    ],
)
def test_not_headings(line):
    assert parse_heading(line) is None


# ---------------------------------------------------------------------------------------------- rate rows
@pytest.mark.parametrize(
    "line",
    ["99010001 Synthetic widget Kg 7.77% 88.8", "5385 99010002 Synthetic thread Kg 6.66% 10", "9901 Synthetic Nil"],
)
def test_rate_rows(line):
    assert parse_rate_row(line) is not None


@pytest.mark.parametrize(
    "line", ["The exporter shall file the claim.", "2023 was a synthetic year", "99010001 Synthetic heading only"]
)
def test_not_rate_rows(line):
    assert parse_rate_row(line) is None


def test_rate_page_flags_relax_only_inside_schedule_documents():
    dense = [f"9901{i:04d} Synthetic item Kg 7.77% 88.8" for i in range(10)]
    sparse = [f"9902{i:04d} Synthetic item Kg 6.66%" for i in range(3)] + ["wrapped description"] * 40
    assert rate_page_flags([dense, dense, sparse]) == [True, True, True]  # schedule doc: relaxed test
    assert rate_page_flags([sentences("p", 40), sentences("q", 40), sparse]) == [False, False, False]


def test_description_words_never_carries_numbers():
    assert description_words("Synthetic widget Kg 7.77% 88.8 Nil . %") == "Synthetic widget Kg"


def test_rate_page_prose_keeps_preamble_drops_wrapped_descriptions():
    preamble = [
        f"In exercise of the synthetic powers conferred under section {i}, the Government amends it." for i in range(3)
    ]
    lines = [*preamble, "99010001 Synthetic widget Kg 7.77% 88.8", "short wrap", "of goods", "99010002 Other Kg 6.66%"]
    prose, dropped = rate_page_prose(lines)
    assert prose == preamble and dropped == 4


def test_schemes_mentioned():
    assert schemes_mentioned("Rebate under the RoDTEP Scheme and duty drawback") == {"RoDTEP", "Drawback"}


# -------------------------------------------------------------------------------------------- manifest
def test_manifest_and_corpus_must_match(tmp_path):
    manifest = tmp_path / "manifest.csv"
    manifest.write_text(
        "file,scheme,doc_kind,notification_no,notification_date,effective_from,effective_to,text_layer,pages\n"
        "A/one.pdf,FTP,policy,n/a,n/a,n/a,,native,1\n",
        encoding="utf-8",
    )
    corpus = tmp_path / "corpus_ocr"
    (corpus / "A").mkdir(parents=True)
    (corpus / "A" / "one.pdf").write_bytes(b"")
    rows = load_manifest(manifest)
    assert rows["A/one.pdf"].notification_no is None  # "n/a" -> null
    assert [m.file for m, _ in match_corpus(corpus, rows)] == ["A/one.pdf"]
    (corpus / "A" / "two.pdf").write_bytes(b"")
    with pytest.raises(ManifestError, match="no manifest row"):
        match_corpus(corpus, rows)
    with pytest.raises(ManifestError, match="ocr_corpus.py"):
        match_corpus(tmp_path / "missing", rows)


def test_doc_meta_title_authority_and_meta_line():
    m = meta(
        file="X/Appendix+4R+wef.pdf", notification_no="SYN/2099 (as printed in header: x)", doc_kind="guidance (FAQ)"
    )
    assert m.title == "Appendix 4R wef (SYN/2099)"
    assert m.authority == "background"
    assert "Notification SYN/2099 dated 2099-01-01" in m.meta_line()
    assert "no end date given" in m.meta_line()


# ------------------------------------------------------------------------------------------ chunk_document
def test_page_range_section_path_and_para_refs():
    pages = [
        page(1, ["Chapter 4", "Synthetic Remission Schemes", "4.55 Ineligible Supplies", *sentences("a", 10)]),
        page(2, sentences("b", 10)),
    ]
    [chunk] = build(meta(), pages)
    assert (chunk["page_from"], chunk["page_to"]) == (1, 2)
    assert (
        chunk["section_path"] == "Policy (SYN/2099) > Chapter 4 Synthetic Remission Schemes > 4.55 Ineligible Supplies"
    )
    assert chunk["para_refs"] == ["4.55"]
    assert chunk["source_doc"] == "Synthetic/Policy.pdf" and chunk["scheme"] == "FTP"


def test_size_bounds_and_overlap_within_a_paragraph():
    pages = [page(1, ["4.1 Long Synthetic Paragraph", *sentences("x", 150)])]
    chunks = build(meta(), pages)
    assert len(chunks) >= 3
    for c in chunks:
        assert c["n_tokens"] <= MAX_EMBED_TOKENS
    for c in chunks[:-1]:
        assert count_tokens(c["text"]) >= MIN_TOKENS
    for a, b in zip(chunks, chunks[1:], strict=False):
        a_lines, b_lines = a["text"].splitlines(), b["text"].splitlines()
        overlap = next(n for n in range(len(b_lines), 0, -1) if a_lines[-n:] == b_lines[:n])
        share = count_tokens("\n".join(b_lines[:overlap])) / count_tokens(a["text"])
        assert 0.05 <= share <= 0.15


def test_new_paragraph_starts_a_new_chunk_without_overlap():
    pages = [page(1, ["4.1 First", *sentences("first", 30), "4.2 Second", *sentences("second", 5)])]
    first, second = build(meta(), pages)
    assert second["text"].startswith("4.2 Second")
    assert second["para_refs"] == ["4.2"]
    assert not set(first["text"].splitlines()) & set(second["text"].splitlines())


def test_small_paragraphs_are_packed_together():
    pages = [page(1, ["4.1 A", *sentences("a", 3), "4.2 B", *sentences("b", 3)])]
    [chunk] = build(meta(), pages)
    assert chunk["para_refs"] == ["4.1", "4.2"]


def test_new_chapter_always_starts_a_new_chunk():
    pages = [page(1, ["Chapter 1", *sentences("a", 3), "Chapter 2", *sentences("b", 3)])]
    chunks = build(meta(), pages)
    assert [c["section_path"].split(" > ")[1] for c in chunks] == ["Chapter 1", "Chapter 2"]


def test_repeated_running_chapter_heading_is_not_a_new_section():
    pages = [
        page(1, ["Chapter 1", "Synthetic Framework", *sentences("a", 8)]),
        page(2, ["Chapter-1", "Synthetic Framework", *sentences("b", 8)]),
    ]
    [chunk] = build(meta(), pages)
    assert chunk["text"].count("Synthetic Framework") == 1
    assert chunk["section_path"].endswith("Chapter 1 Synthetic Framework")


def test_table_rows_are_never_split_and_header_repeats():
    header = ["S.No.", "Synthetic category", "Synthetic time limit"]
    rows = [[str(i), f"Synthetic application category number {i} for the test", "Synthetic days"] for i in range(80)]
    chunks = build(meta(), [page(1, ["Synthetic table follows.", RawTable([header, *rows])])])
    table_chunks = [c for c in chunks if c["chunk_type"] == "table"]
    assert len(table_chunks) >= 2
    row_texts = {" | ".join(r) for r in rows}
    seen = []
    for c in table_chunks:
        lines = c["text"].splitlines()
        assert lines[0] == " | ".join(header)
        seen += [ln for ln in lines[1:]]
        assert all(ln in row_texts for ln in lines[1:])
    assert sorted(seen) == sorted(row_texts)  # every row exactly once, whole


def test_rate_pages_give_one_summary_per_schedule_and_chapter_without_rates():
    sched1 = ["Schedule 1: Rates of synthetic levies", "CHAPTER – 99", "SYNTHETIC GOODS"]
    rows99 = [f"9901{i:04d} Synthetic widget type {i} Kg 7.77% 88.8" for i in range(8)]
    rows98 = [f"9801{i:04d} Synthetic gadget Kg 6.66% 55.5" for i in range(6)]
    sched2 = ["Schedule 2: Rates of other synthetic levies", *rows99]
    m = meta(scheme="RoSCTL", file="Synthetic/Schedules.pdf")
    pages = [page(1, [*sched1, *rows99, *rows98], rate=True), page(2, sched2, rate=True)]
    chunks = build(m, pages)
    summaries = [c for c in chunks if c["chunk_type"] == "rate_table_summary"]
    keys = sorted(c["section_path"].split(" > ", 1)[1] for c in summaries)
    assert keys == [
        "Schedule 1 Rates of synthetic levies > HS chapter 98",
        "Schedule 1 Rates of synthetic levies > HS chapter 99",
        "Schedule 2 Rates of other synthetic levies > HS chapter 99",
    ]
    for c in chunks:
        for value in SYNTHETIC_RATES:
            assert value not in c["text"] and value not in c["embed_text"]
        assert "%" not in c["text"]
    ch99 = next(
        c for c in summaries if c["section_path"].endswith("Schedule 1 Rates of synthetic levies > HS chapter 99")
    )
    assert "8 tariff lines" in ch99["text"] and "99010000 to 99010007" in ch99["text"]
    assert "(Synthetic Goods)" in ch99["text"] and "data/rates/rosctl.csv" in ch99["text"]
    assert ch99["schemes"] == ["RoSCTL"] and (ch99["page_from"], ch99["page_to"]) == (1, 1)


def test_schedule_rows_off_rate_pages_are_dropped_in_schedule_documents():
    rows = [f"9901{i:04d} Synthetic widget Kg 7.77% 88.8" for i in range(8)]
    stray = RawTable(
        [["Tariff", "Description", "Rate"], ["99020001", "Synthetic", "6.66%"], ["99020002", "Other", "6.66%"]]
    )
    pages = [page(1, rows, rate=True), page(2, [*sentences("note", 3), stray, "99030001 Synthetic Kg 6.66% 55.5"])]
    chunks = build(meta(scheme="Drawback"), pages)
    for c in chunks:
        assert not any(v in c["text"] for v in SYNTHETIC_RATES)


def test_scheme_tags_for_ftp_text_about_rodtep():
    [chunk] = build(
        meta(), [page(1, ["4.55 Ineligible", "Exports not eligible under the RoDTEP Scheme.", *sentences("z", 4)])]
    )
    assert chunk["schemes"] == ["FTP", "RoDTEP"]


def test_hindi_lines_never_reach_a_chunk():
    hindi = "रजिस्ट्री सं डी"
    [chunk] = build(meta(), [page(1, [hindi, *sentences("e", 4)])])
    assert not re.search("[ऀ-ॿ]", chunk["text"])


def test_output_is_deterministic():
    pages = [page(1, ["4.1 A", *sentences("a", 60)], ["4.2 B", *sentences("b", 60)])]
    assert to_jsonl(build(meta(), pages)) == to_jsonl(build(meta(), pages))


def test_ids_are_sequential_and_keys_unique():
    chunks = build(meta(), [page(1, ["4.1 A", *sentences("a", 100)])])
    assert [c["id"] for c in chunks] == list(range(1, len(chunks) + 1))
    assert len({c["chunk_key"] for c in chunks}) == len(chunks)


def test_garbled_ocr_is_flagged_without_fabricating_content():
    m = meta(
        scheme="RoDTEP",
        file="RoDTEP/41_Notification_2026_27.pdf",
        notification_no="41/2026-27",
        text_layer="ocr",
        pages=1,
        notes="Number and date read from page image (OCR text garbled: 'I tZOZe-Zl')",
    )
    garbled_lines = [
        "Notification No: I tZOZe-Zl",
        "Dated: 3oSSeptem ber 2026",
        "The RoDTEP Scheme shall continue up to 3l't December 2026.",
    ]
    [chunk] = build(m, [page(1, garbled_lines)])
    assert chunk["ocr_review_required"] is True
    assert chunk["ocr_warnings"]
    assert "I tZOZe-Zl" in chunk["text"]
    assert "41/2026-27" not in chunk["text"]  # never fabricates missing text


def test_rupee_cap_rows_and_sparse_tail_schedule_pages_are_detected():
    assert parse_rate_row("4722 99032190 Synthetic timber m3 Rs. 280") is not None
    dense = [f"9901{i:04d} Synthetic timber m3 Rs. 280" for i in range(10)]
    tail_with_header = [
        "Tariff Item",
        "Description of Goods",
        "RODTEP Rate as % age of FOB value",
        "Cap (Rs. per UQC)",
        "54 99059990 Other 0.50% - kg",
    ]
    flags = rate_page_flags([dense, dense, tail_with_header])
    assert flags == [True, True, True]


def test_split_rate_table_on_non_rate_page_of_schedule_doc_is_dropped():
    dense = [f"9901{i:04d} Synthetic item Kg 7.77% 88.8" for i in range(8)]
    split_rate = RawTable(
        [
            ["UQC", "Rate as % age of FOB (#)", "Cap (Rs. Per UQC)"],
            ["m3", "Rs. 280", ""],
            ["kg", "0.50%", ""],
        ]
    )
    pages = [page(1, dense, rate=True), page(2, ["General Schedule Note.", split_rate])]
    records, stats = chunk_document(meta(scheme="RoDTEP"), pages)
    assert stats.rate_tables_dropped == 1
    for c in records:
        assert "Rs. 280" not in c["text"] and "0.50%" not in c["text"]
        assert c["chunk_type"] != "table"


def test_amendment_prose_redacts_rates_and_caps_while_preserving_non_rate_text():
    m = meta(scheme="Drawback", doc_kind="amendment", file="Synthetic/Amend.pdf")
    lines = [
        "(b) against tariff item 99020201, for the entry in column (5), the entry “251.2”",
        "shall be substituted;",
        "(f) against tariff item 99030300, -",
        "(i) for the entries in column (2), the words “Synthetic Leather Gloves”",
        "shall be substituted;",
        "(ii) for the entries in column (3), the word “Piece” shall be substituted;",
        "(iv) in Chapter-99, -",
        "(a) against tariff item 99020100, -",
        "(i) for the entry in column (4), the entry “3%” shall be substituted;",
        "(ii) for the entry in column (5), the entry “68.9” shall be substituted;",
        "(b) against tariff item 99020200, for the entry in column (4) “2.6%” shall be",
        "substituted;",
    ]
    records, stats = chunk_document(m, [page(1, lines)])
    assert stats.rate_redactions == 4
    combined = "\n".join(c["text"] for c in records)
    for forbidden in ("251.2", "3%", "68.9", "2.6%"):
        assert forbidden not in combined
    assert "99020201" in combined
    assert "Synthetic Leather Gloves" in combined
    assert "Piece" in combined
    assert "[CAP_REDACTED]" in combined and "[RATE_REDACTED]" in combined
    assert any("rate_cap_redacted_from_amendment_prose" in c["audit_flags"] for c in records)


def test_chunk_budget_respects_500_token_limit_even_when_section_path_grows():
    m = meta(
        scheme="RoSCTL",
        file="Synthetic/LongCompendium.pdf",
        notification_no="SYN/12015/40/2023-TTP",
    )
    deep_heading = "2.1.1 The Client ministry will select an organization in accordance with synthetic procedures"
    pages = [page(1, ["SECTION - 2", "2. INSTRUCTIONS TO APPLICANTS", deep_heading, *sentences("p", 35)])]
    chunks = build(m, pages)
    assert len(chunks) >= 2
    for c in chunks:
        assert c["n_tokens"] <= MAX_EMBED_TOKENS
