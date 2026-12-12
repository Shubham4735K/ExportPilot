"""Tests for scripts/render_testset_pdfs.py against the golden cases (synthetic data only)."""

import copy
import importlib.util
import json
from pathlib import Path

import pytest

from app.models import DOC_TYPES
from app.normalise.build import shipment_from_fixture

pymupdf = pytest.importorskip("pymupdf")

ROOT = Path(__file__).resolve().parents[2]
CASES = sorted(p.parent.name for p in (ROOT / "data" / "testset").glob("*/shipment.json"))

_spec = importlib.util.spec_from_file_location("render_testset_pdfs", ROOT / "scripts" / "render_testset_pdfs.py")
render = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(render)


def _path(case: str) -> Path:
    return ROOT / "data" / "testset" / case / "shipment.json"


def _load(case: str) -> dict:
    return json.loads(_path(case).read_text(encoding="utf-8"))


def _text(pdf_bytes: bytes) -> str:
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as pdf:
        return " ".join(" ".join(page.get_text() for page in pdf).split())


@pytest.mark.parametrize("case", CASES)
def test_every_value_the_team_builds_is_printed(case):
    fixture = _load(case)
    built = shipment_from_fixture(fixture).per_document
    for doc_type in DOC_TYPES:
        text = _text(render.render_pdf(fixture, doc_type))
        assert "SYNTHETIC SAMPLE" in text
        for path, field in built[doc_type].items():
            if field.value not in (None, ""):
                assert field.value in text, f"{case} {doc_type} {path}"


def test_prices_and_freight_are_printed():
    text = _text(render.render_pdf(_load("E3"), "invoice"))
    for expected in ("Freight: 2000", "Insurance: 500", "Unit Price: 4.00", "Amount: 50000.00"):
        assert expected in text


def test_planted_defect_appears_on_one_document_only():
    fixture = _load("T2")
    assert "Quantity: 2900" in _text(render.render_pdf(fixture, "packing_list"))
    assert "Quantity: 2900" not in _text(render.render_pdf(fixture, "invoice"))


def test_missing_value_is_left_out():
    assert "exporter.ad_code" not in render.document_fields(_load("E5"), "shipping_bill")


def test_unknown_override_is_rejected():
    fixture = _load("T1")
    fixture["per_document"]["invoice"] = {"items[0].quantty": "1"}
    with pytest.raises(ValueError, match="unknown override"):
        render.render_pdf(fixture, "invoice")


def test_unprintable_character_is_rejected():
    fixture = _load("T1")
    fixture["consignee"]["name"] = "₹ Buyer"
    with pytest.raises(ValueError, match="cannot print"):
        render.render_pdf(fixture, "invoice")


def test_same_input_gives_same_bytes():
    fixture = _load("T1")
    assert render.render_pdf(fixture, "invoice") == render.render_pdf(copy.deepcopy(fixture), "invoice")


def test_long_shipment_spills_to_more_pages_with_banner():
    fixture = _load("T1")
    fixture["items"] = fixture["items"] * 12
    with pymupdf.open(stream=render.render_pdf(fixture, "invoice"), filetype="pdf") as pdf:
        assert pdf.page_count > 1
        assert all("SYNTHETIC SAMPLE" in page.get_text() for page in pdf)


def test_render_all_writes_four_files(tmp_path):
    written = render.render_all(_path("T1"), tmp_path)
    assert [p.name for p in written] == [f"{d}.pdf" for d in DOC_TYPES]
    assert all(p.stat().st_size > 0 for p in written)
