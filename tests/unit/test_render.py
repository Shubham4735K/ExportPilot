"""Tests for scripts/render_testset_pdfs.py (synthetic data only)."""

import copy
import importlib.util
import json
from pathlib import Path

import pytest

pymupdf = pytest.importorskip("pymupdf")

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "tests" / "fixtures" / "synth_shipment.json"

_spec = importlib.util.spec_from_file_location(
    "render_testset_pdfs", ROOT / "scripts" / "render_testset_pdfs.py"
)
render = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(render)

DOC_TYPES = ["invoice", "packing_list", "shipping_bill", "purchase_order"]


@pytest.fixture
def shipment() -> dict:
    return json.loads(SAMPLE.read_text(encoding="utf-8"))


def _text(pdf_bytes: bytes) -> str:
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as pdf:
        return " ".join(" ".join(page.get_text() for page in pdf).split())


@pytest.mark.parametrize("doc_type", DOC_TYPES)
def test_pdf_contains_every_field_value(shipment, doc_type):
    text = _text(render.render_pdf(shipment, doc_type))
    fields = render.document_fields(shipment, doc_type)
    assert fields
    for path, value in fields.items():
        assert value in text, path
    assert "SYNTHETIC SAMPLE" in text


def test_override_changes_only_that_document(shipment):
    assert render.document_fields(shipment, "invoice")["items[0].quantity"] == "500"
    assert (
        render.document_fields(shipment, "packing_list")["items[0].quantity"] == "480"
    )
    assert "Quantity: 480" in _text(render.render_pdf(shipment, "packing_list"))
    assert "Quantity: 500" in _text(render.render_pdf(shipment, "invoice"))


def test_null_override_leaves_field_out(shipment):
    shipment["per_document"] = {"shipping_bill": {"exporter.ad_code": None}}
    assert "exporter.ad_code" not in render.document_fields(shipment, "shipping_bill")
    assert "SYNTH-AD-001" not in _text(render.render_pdf(shipment, "shipping_bill"))


def test_unknown_override_is_rejected(shipment):
    shipment["per_document"] = {"invoice": {"items[0].quantty": "1"}}
    with pytest.raises(ValueError, match="unknown override"):
        render.render_pdf(shipment, "invoice")


def test_unprintable_character_is_rejected(shipment):
    shipment["consignee"]["name"] = {"value": "₹ Buyer"}
    with pytest.raises(ValueError, match="cannot print"):
        render.render_pdf(shipment, "invoice")


def test_same_input_gives_same_bytes(shipment):
    assert render.render_pdf(shipment, "invoice") == render.render_pdf(
        copy.deepcopy(shipment), "invoice"
    )


def test_long_shipment_spills_to_more_pages_with_banner(shipment):
    shipment["items"] = shipment["items"] * 12
    with pymupdf.open(
        stream=render.render_pdf(shipment, "invoice"), filetype="pdf"
    ) as pdf:
        assert pdf.page_count > 1
        assert all("SYNTHETIC SAMPLE" in page.get_text() for page in pdf)


def test_render_all_writes_four_files(tmp_path):
    written = render.render_all(SAMPLE, tmp_path)
    assert [p.name for p in written] == [f"{d}.pdf" for d in DOC_TYPES]
    assert all(p.stat().st_size > 0 for p in written)
