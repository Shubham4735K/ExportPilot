"""H6 unit tests for scanned PDF (OCR / vision fallback) and phone-photo extraction."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pymupdf

from app.extraction import (
    OCR_VERIFIED_CAP,
    SPECS,
    VISION_CONFIDENCE_CAP,
    extract,
    extract_document,
    read_pdf,
)
from app.llm import FakeProvider, ProviderChain, ProviderError
from app.normalise import build_shipment


def _make_png_bytes() -> bytes:
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 400, 200), False)
    pix.clear_with(255)
    return pix.tobytes("png")


def _make_scanned_pdf_bytes() -> bytes:
    png_bytes = _make_png_bytes()
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_image(page.rect, stream=png_bytes)
    return doc.tobytes()


def _fake_invoice_payload(*, include_snippet: bool) -> str:
    spec = SPECS["invoice"]
    snip = "Exporter Name: Apex Garments Pvt Ltd" if include_snippet else None
    header = {spec.attr(k): {"value": None, "snippet": None, "confidence": 0.0} for k in spec.header}
    header["exporter_name"] = {"value": "Apex Garments Pvt Ltd", "snippet": snip, "confidence": 0.96}
    header["incoterm"] = {
        "value": "FOB",
        "snippet": "Incoterm: FOB" if include_snippet else None,
        "confidence": 0.92,
    }
    header["currency"] = {
        "value": "USD",
        "snippet": "Currency: USD" if include_snippet else None,
        "confidence": 0.91,
    }
    header["invoice_value"] = {
        "value": "15500",
        "snippet": "Invoice Value: 15500" if include_snippet else None,
        "confidence": 0.90,
    }

    item = {spec.attr(k): {"value": None, "snippet": None, "confidence": 0.0} for k in spec.item}
    item["description"] = {
        "value": "Cotton T-Shirts",
        "snippet": "Description: Cotton T-Shirts" if include_snippet else None,
        "confidence": 0.94,
    }
    item["hs_code"] = {
        "value": "61091000",
        "snippet": "HS Code: 61091000" if include_snippet else None,
        "confidence": 0.93,
    }
    item["quantity"] = {
        "value": "5000",
        "snippet": "Quantity: 5000" if include_snippet else None,
        "confidence": 0.95,
    }
    item["uqc"] = {"value": "PCS", "snippet": "UQC: PCS" if include_snippet else None, "confidence": 0.92}
    return json.dumps({"header": header, "items": [item]})


def test_phone_photo_png_uses_vision_mode_caps_confidence_and_warns(tmp_path: Path):
    photo_path = tmp_path / "phone_invoice.png"
    png_bytes = _make_png_bytes()
    photo_path.write_bytes(png_bytes)

    provider = FakeProvider(lambda s, p: _fake_invoice_payload(include_snippet=False))
    client = ProviderChain([provider])
    doc = extract_document(client, photo_path, "invoice", shipment_id="s_photo", doc_id="d_photo")

    assert len(provider.calls) == 1 and provider.calls[0]["images"] == [png_bytes]
    assert doc.status == "extracted"
    assert doc.input_mode == "vision"
    assert doc.pages == 1
    assert any("lower confidence" in w.lower() for w in doc.warnings)

    exp = doc.fields["exporter.name"]
    assert exp.value == "Apex Garments Pvt Ltd"
    assert exp.source == "vision"
    assert exp.verified_in_source is False
    assert exp.confidence <= VISION_CONFIDENCE_CAP
    assert doc.fields["items[0].hs_code"].confidence <= VISION_CONFIDENCE_CAP


def test_scanned_pdf_vision_fallback_renders_pages_and_normalises_cleanly():
    scanned_pdf = _make_scanned_pdf_bytes()
    assert read_pdf(scanned_pdf).has_text is False

    provider = FakeProvider(lambda s, p: _fake_invoice_payload(include_snippet=False))
    client = ProviderChain([provider])
    doc = extract(
        scanned_pdf,
        "invoice",
        "d_scan_vision",
        client=client,
        filename="scan_inv.pdf",
        shipment_id="s_scan",
        allow_ocr=False,
        allow_vision=True,
    )

    assert len(provider.calls) == 1 and len(provider.calls[0]["images"]) == 1
    assert provider.calls[0]["images"][0].startswith(b"\x89PNG\r\n\x1a\n")
    assert doc.status == "extracted"
    assert doc.input_mode == "vision"
    assert any("lower confidence" in w.lower() for w in doc.warnings)
    assert doc.fields["items[0].quantity"].source == "vision"
    assert doc.fields["items[0].quantity"].confidence <= VISION_CONFIDENCE_CAP

    shipment = build_shipment(None, [doc], shipment_id="s_scan")
    assert shipment.items[0].hs_code.value == "61091000"
    assert shipment.items[0].uqc.value == "Piece"


def test_scanned_pdf_ocr_path_sets_ocr_mode_caps_confidence_and_warns(monkeypatch):
    scanned_pdf = _make_scanned_pdf_bytes()
    ocr_text = "\n".join(
        [
            "COMMERCIAL INVOICE",
            "Exporter Name: Apex Garments Pvt Ltd",
            "Incoterm: FOB",
            "Currency: USD",
            "Invoice Value: 15500",
            "Item 1:",
            "Description: Cotton T-Shirts",
            "HS Code: 61091000",
            "Quantity: 5000",
            "UQC: PCS",
        ]
    )
    monkeypatch.setattr(sys.modules["app.extraction.extract"], "ocr_pdf_bytes", lambda data: [ocr_text])

    client = ProviderChain([FakeProvider(lambda s, p: _fake_invoice_payload(include_snippet=True))])
    doc = extract(
        scanned_pdf,
        "invoice",
        "d_ocr",
        client=client,
        filename="scan_ocr.pdf",
        allow_ocr=True,
        allow_vision=True,
    )

    assert doc.status == "extracted"
    assert doc.input_mode == "ocr"
    assert any("lower confidence" in w.lower() for w in doc.warnings)

    exp = doc.fields["exporter.name"]
    assert exp.value == "Apex Garments Pvt Ltd"
    assert exp.source == "ocr"
    assert exp.verified_in_source is True
    assert exp.confidence <= OCR_VERIFIED_CAP


def test_vision_provider_failure_returns_failed_status():
    client = ProviderChain([FakeProvider(lambda s, p: (_ for _ in ()).throw(ProviderError("vision down")))])
    doc = extract(_make_png_bytes(), "invoice", "d_fail", client=client, filename="photo.png")
    assert doc.status == "failed"
    assert any("manual" in w.lower() for w in doc.warnings)
