"""Rate repository: validity boundaries, exact lookups, refusal of bad data."""

from __future__ import annotations

import csv
import shutil
from datetime import date
from pathlib import Path

import pytest

from app.rates import CsvRateRepository, RateDataError


@pytest.mark.parametrize(
    ("day", "window"),
    [("2026-09-30", None), ("2026-10-01", "RODTEP-W3"), ("2026-12-31", "RODTEP-W3"), ("2027-01-01", None)],
)
def test_rodtep_window_boundaries(repo, day, window):
    w = repo.window("RoDTEP", date.fromisoformat(day))
    assert (w.window_id if w else None) == window


@pytest.mark.parametrize(("day", "found"), [("2024-10-09", False), ("2024-10-10", True), ("2024-10-11", True)])
def test_rate_row_effective_from_boundary(repo, day, found):
    assert (repo.rodtep("52051110", "4R", date.fromisoformat(day)) is not None) is found


def test_exact_hs_only(repo):
    d = date(2026, 11, 20)
    assert repo.rodtep("52051110", "4R", d) is not None
    assert repo.rodtep("5205111", "4R", d) is None
    assert repo.rodtep("52051190", "4R", d) is None  # sibling line not loaded: no guess
    assert repo.rodtep("52051110", "4RE", d) is None  # other appendix not loaded: no fallback


def test_rosctl_returns_state_then_central(repo):
    rows = repo.rosctl("610901", date(2026, 11, 16))
    assert [r.basis for r in rows] == ["state", "central"]


def test_air_mapping_exact(repo):
    d = date(2026, 11, 16)
    assert repo.air_item("61091000", "drawback", d).air_item == "610901"
    assert repo.air_item("61091090", "drawback", d) is None


def _copy_rates(src: Path, dst: Path) -> Path:
    shutil.copytree(src, dst)
    shutil.copy(src.parent / "manifest.csv", dst.parent / "manifest.csv")
    return dst


def test_copy_loads_cleanly(tmp_path, rates_dir):
    CsvRateRepository(_copy_rates(rates_dir, tmp_path / "rates"))  # baseline for the negative tests below


@pytest.mark.parametrize("source", ["SPEC.md", "data/rates/rodtep.csv", "RoDTEP/Appendix 4R (copy).pdf"])
def test_loader_rejects_non_corpus_source(tmp_path, rates_dir, source):
    d = _copy_rates(rates_dir, tmp_path / "rates")
    _edit(d / "rodtep.csv", "4R-5396", "source", source)
    with pytest.raises(RateDataError, match="not a corpus file"):
        CsvRateRepository(d)


def test_loader_requires_manifest(tmp_path, rates_dir):
    d = tmp_path / "rates"
    shutil.copytree(rates_dir, d)
    with pytest.raises(RateDataError, match="manifest"):
        CsvRateRepository(d)


def _edit(path: Path, row_id: str, field: str, value: str) -> None:
    with path.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    for r in rows:
        if r.get("row_id") == row_id:
            r[field] = value
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


@pytest.mark.parametrize("field", ["source", "page", "effective_from", "verified_by", "verified_on"])
def test_loader_rejects_missing_provenance(tmp_path, rates_dir, field):
    d = _copy_rates(rates_dir, tmp_path / "rates")
    _edit(d / "rodtep.csv", "4R-5396", field, "")
    with pytest.raises(RateDataError, match="provenance"):
        CsvRateRepository(d)


def test_loader_rejects_non_decimal_rate(tmp_path, rates_dir):
    d = _copy_rates(rates_dir, tmp_path / "rates")
    _edit(d / "drawback.csv", "DBK-610901", "rate_pct", "3.1%")
    with pytest.raises(RateDataError, match="decimal"):
        CsvRateRepository(d)


def test_loader_rejects_duplicate_row_id(tmp_path, rates_dir):
    d = _copy_rates(rates_dir, tmp_path / "rates")
    _edit(d / "rodtep.csv", "4R-6010", "row_id", "4R-5396")
    with pytest.raises(RateDataError, match="duplicate"):
        CsvRateRepository(d)


def test_overlapping_rows_are_an_error_not_a_choice(tmp_path, rates_dir):
    d = _copy_rates(rates_dir, tmp_path / "rates")
    _edit(d / "rodtep.csv", "4R-6010", "hs_code", "52051110")  # two 4R rows for one HS, both valid
    repo = CsvRateRepository(d)  # loads: overlap is detected at lookup, never resolved by picking one
    with pytest.raises(RateDataError, match="overlapping"):
        repo.rodtep("52051110", "4R", date(2026, 11, 20))
