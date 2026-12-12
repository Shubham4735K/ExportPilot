"""Integrity checks for the hand-extracted corpus data (data/rates, data/rules, data/testset).

- Every rate row carries full provenance (CLAUDE.md rule 4) and parses as Decimal (rule 3).
- Every verified quote / rate key is found on its cited page of data/corpus_ocr (span check).
  A few quotes cannot be found in the text layer for layout or OCR reasons; they were checked against
  the page image and are listed in TEXT_LAYER_EXCEPTIONS. Anything else that fails is a real error.
- Golden expected.json totals equal the sum of their eligible lines.
"""

from __future__ import annotations

import csv
import json
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
RATES = ROOT / "data" / "rates"
RULES = ROOT / "data" / "rules" / "rules_candidates.json"
TESTSET = ROOT / "data" / "testset"
CORPUS_OCR = ROOT / "data" / "corpus_ocr"

PROVENANCE = ("source", "page", "effective_from", "verified_by", "verified_on")
RATE_FILES = {
    "rodtep.csv": ("hs_code", ("rate_pct", "cap_per_unit")),
    "rosctl.csv": ("air_item", ("rate_pct", "cap_per_unit")),
    "drawback.csv": ("tariff_item", ("rate_pct", "cap_per_unit")),
}

# (source, page) pairs whose quote was verified on the page image but is not recoverable from the text layer.
TEXT_LAYER_EXCEPTIONS = {
    ("RoDTEP/41_Notification_2026_27.pdf", 1): "scanned; OCR garbles dates and the notification number",
}


def rows(name: str) -> list[dict[str, str]]:
    with (RATES / name).open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


_page_cache: dict[tuple[str, int], str] = {}


def page_text(source: str, page: int) -> str:
    pdfplumber = pytest.importorskip("pdfplumber")
    path = CORPUS_OCR / source
    if not path.exists():
        pytest.skip("data/corpus_ocr missing; run python scripts/ocr_corpus.py")
    key = (source, page)
    if key not in _page_cache:
        with pdfplumber.open(path) as doc:
            plumber = doc.pages[page - 1].extract_text() or ""
        # pdfplumber interleaves two-column pages; pypdfium2 follows the content stream order. Accept either.
        pdfium = pytest.importorskip("pypdfium2")
        stream = pdfium.PdfDocument(str(path))[page - 1].get_textpage().get_text_range()
        _page_cache[key] = norm(plumber) + "|" + norm(stream)
    return _page_cache[key]


# ---------------------------------------------------------------- rate tables
@pytest.mark.parametrize("name", [*RATE_FILES, "scheme_validity.csv", "hs_air_map.csv"])
def test_rate_rows_have_full_provenance(name: str) -> None:
    for row in rows(name):
        missing = [f for f in PROVENANCE if not row.get(f)]
        assert not missing, f"{name} {row}: missing {missing}"
        assert "effective_to" in row, f"{name}: effective_to column required (may be empty = open-ended)"
        assert int(row["page"]) >= 1
        assert (CORPUS_OCR.parent / "corpus" / row["source"]).exists(), f"{name}: {row['source']} not in corpus"


@pytest.mark.parametrize("name", list(RATE_FILES))
def test_rate_values_are_decimal_strings(name: str) -> None:
    _, money_cols = RATE_FILES[name]
    for row in rows(name):
        for col in money_cols:
            if row[col]:
                try:
                    Decimal(row[col])
                except InvalidOperation:
                    pytest.fail(f"{name} {row['row_id']}: {col}={row[col]!r} is not a decimal")


def test_rodtep_hs_codes_are_8_digit_and_unique_per_basis() -> None:
    seen = set()
    for row in rows("rodtep.csv"):
        assert re.fullmatch(r"\d{8}", row["hs_code"]), row
        key = (row["hs_code"], row["appendix"], row["effective_from"])
        assert key not in seen, f"duplicate {key}"
        seen.add(key)


@pytest.mark.parametrize("name", list(RATE_FILES))
def test_rate_keys_appear_on_cited_page(name: str) -> None:
    key_col, _ = RATE_FILES[name]
    for row in rows(name):
        assert norm(row[key_col]) in page_text(row["source"], int(row["page"])), row["row_id"]


def test_validity_quotes_appear_on_cited_page() -> None:
    for row in rows("scheme_validity.csv"):
        src = (row["source"], int(row["page"]))
        if src in TEXT_LAYER_EXCEPTIONS:
            continue
        assert norm(row["quote"]) in page_text(*src), row["window_id"]


# ---------------------------------------------------------------- rules
def test_verified_rule_quotes_appear_on_cited_page() -> None:
    rules = json.loads(RULES.read_text(encoding="utf-8"))["rules"]
    for rule in rules:
        if not rule["verified_by"]:
            continue
        assert rule["verified_on"], rule["id"]
        for s in rule["sources"]:
            src = (s["source"], s["page"])
            if src in TEXT_LAYER_EXCEPTIONS:
                continue
            assert norm(s["quote"]) in page_text(*src), f"{rule['id']}: quote not on {src}"


def test_shortlisted_rules_are_verified() -> None:
    rules = json.loads(RULES.read_text(encoding="utf-8"))["rules"]
    for rule in rules:
        if rule["status"] == "shortlisted":
            assert rule["verified_by"] and rule["verified_on"] and rule["sources"], rule["id"]


# ---------------------------------------------------------------- golden set
CASES = sorted(p.name for p in TESTSET.iterdir() if (p / "expected.json").exists()) if TESTSET.exists() else []


@pytest.mark.parametrize("case", CASES)
def test_golden_totals_add_up(case: str) -> None:
    exp = json.loads((TESTSET / case / "expected.json").read_text(encoding="utf-8"))
    assert exp["synthetic"] is True
    sums = {"RoDTEP": Decimal(0), "RoSCTL": Decimal(0), "Drawback": Decimal(0)}
    for line in exp["incentives"]:
        if line["status"] == "eligible":
            sums[line["scheme"]] += Decimal(line["amount"])
        else:
            assert line["amount"] is None, f"{case}: refused line must not carry an amount"
    for scheme, total in sums.items():
        assert Decimal(exp["totals"][scheme]) == total, f"{case} {scheme}"
    assert Decimal(exp["totals"]["total"]) == sum(sums.values())


@pytest.mark.parametrize("case", CASES)
def test_golden_after_horizon_has_no_amounts(case: str) -> None:
    exp = json.loads((TESTSET / case / "expected.json").read_text(encoding="utf-8"))
    if exp["sb_date"] > "2026-12-31":
        assert all(line["status"] == "validity must be confirmed" for line in exp["incentives"])
