"""H5 unit & end-to-end tests for build_shipment(manual, documents) -> Shipment."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

from app.extraction import SPECS, extract_document
from app.llm import FakeProvider, ProviderChain
from app.models import DOC_TYPES, Document, ExtractedField, ShipmentCreate, manual
from app.normalise import build_shipment
from app.rates import CsvRateRepository
from app.rules.engine import evaluate

ROOT = Path(__file__).resolve().parents[3]
TITLES = {spec.title: doc_type for doc_type, spec in SPECS.items()}


def _oracle_client() -> ProviderChain:
    def oracle(system: str, prompt: str) -> str:
        text = prompt.split("Document text:\n", 1)[1]
        lines = [ln for ln in text.splitlines() if ln and not ln.startswith("[page")]
        doc_type = next(TITLES[ln] for ln in lines if ln in TITLES)
        spec = SPECS[doc_type]
        blocks: list[list[str]] = [[]]
        for ln in lines:
            if ln.startswith("Item "):
                blocks.append([])
            else:
                blocks[-1].append(ln)

        def pick(block: list[str], label: str) -> dict:
            for ln in block:
                if ln.startswith(f"{label}: "):
                    return {"value": ln.split(": ", 1)[1], "snippet": ln, "confidence": 0.95}
            return {"value": None, "snippet": None, "confidence": 0.0}

        return json.dumps(
            {
                "header": {spec.attr(k): pick(blocks[0], label) for k, label in spec.header.items()},
                "items": [{spec.attr(k): pick(b, label) for k, label in spec.item.items()} for b in blocks[1:]],
            }
        )

    return ProviderChain([FakeProvider(oracle)])


def _doc(doc_type: str, fields: dict[str, ExtractedField[str]], doc_id: str | None = None) -> Document:
    return Document(
        id=doc_id or f"doc_{doc_type}",
        shipment_id="ship_test",
        doc_type=doc_type,  # type: ignore[arg-type]
        filename=f"{doc_type}.pdf",
        sha256="0" * 64,
        pages=1,
        input_mode="pdf_text",
        status="extracted",
        fields=fields,
        uploaded_at=datetime.now(UTC),
    )


def test_build_shipment_keeps_per_document_and_user_edits_win():
    sb_doc = _doc(
        "shipping_bill",
        {
            "exporter.name": ExtractedField(
                value="Apex Garments Pvt Ltd",
                raw_text="Apex Garments Pvt Ltd",
                confidence=0.92,
                source="pdf_text",
                doc_id="doc_sb",
                page=1,
                snippet="Exporter Name: Apex Garments Pvt Ltd",
                verified_in_source=True,
            ),
            "sb_date": ExtractedField(value="16 Nov 2026", raw_text="16 Nov 2026", source="pdf_text", doc_id="doc_sb"),
            "fob_inr": ExtractedField(value="12,50,000", raw_text="12,50,000", source="pdf_text", doc_id="doc_sb"),
            "items[0].hs_code": ExtractedField(value="6109.10.00", raw_text="6109.10.00", source="pdf_text"),
            "items[0].quantity": ExtractedField(value="5,000", raw_text="5,000", source="pdf_text"),
            "items[0].uqc": ExtractedField(value="PCS", raw_text="PCS", source="pdf_text"),
            "items[0].fob_inr": ExtractedField(value="12,50,000", raw_text="12,50,000", source="pdf_text"),
        },
        doc_id="doc_sb",
    )
    inv_doc = _doc(
        "invoice",
        {
            "items[0].hs_code": ExtractedField(value="6109.90.00", raw_text="6109.90.00", source="pdf_text"),
            "items[0].quantity": ExtractedField(
                value="4900", raw_text="4900", source="manual", user_edited=True, doc_id="doc_inv"
            ),
            "items[0].unit_price": ExtractedField(value="USD 3.10", raw_text="USD 3.10", source="pdf_text"),
            "items[0].amount": ExtractedField(value="15,190.00", raw_text="15,190.00", source="pdf_text"),
        },
        doc_id="doc_inv",
    )
    stale_inv = _doc(
        "invoice",
        {
            "items[0].quantity": ExtractedField(value="100", raw_text="100", source="pdf_text"),
        },
        doc_id="doc_inv_old",
    )

    req = ShipmentCreate(
        product_desc="Cotton T-Shirts",
        hs_code="61091000",
        destination_country="DE",
        mode="sea",
        incoterm="FOB",
    )
    shipment = build_shipment(req, [sb_doc, inv_doc, stale_inv], shipment_id="ship_1")

    assert shipment.id == "ship_1"
    assert shipment.mode_of_input == "documents"
    assert shipment.destination_country == "DE"
    assert shipment.transport_mode == "sea"

    # Provenance carried through onto canonical ExtractedFields
    assert shipment.exporter.name.value == "Apex Garments Pvt Ltd"
    assert shipment.exporter.name.doc_id == "doc_sb"
    assert shipment.exporter.name.page == 1
    assert shipment.exporter.name.verified_in_source is True

    # Normalised Indian commas & dates & HS codes
    assert shipment.sb_date.value == date(2026, 11, 16)
    assert shipment.fob_inr.value == Decimal("1250000")
    assert shipment.items[0].hs_code.value == "61091000"
    assert shipment.items[0].hs_code.raw_text == "6109.10.00"
    assert shipment.items[0].uqc.value == "Piece"
    assert shipment.items[0].unit_price.value == Decimal("3.10")
    assert shipment.items[0].amount.value == Decimal("15190.00")

    # User-edited invoice quantity beats stale upload and non-edited shipping bill on canonical merge
    assert shipment.per_document["invoice"]["items[0].quantity"].value == "4900"
    assert shipment.items[0].quantity.value == Decimal("4900")
    assert shipment.items[0].quantity.user_edited is True

    # Cross-document mismatch evidence preserved in per_document
    assert shipment.per_document["shipping_bill"]["items[0].hs_code"].value == "6109.10.00"
    assert shipment.per_document["invoice"]["items[0].hs_code"].value == "6109.90.00"


def test_build_shipment_handles_invalid_values_without_crashing():
    bad_doc = _doc(
        "shipping_bill",
        {
            "sb_date": ExtractedField(value="not-a-date", raw_text="not-a-date", source="pdf_text"),
            "fob_inr": ExtractedField(value="Rs. ?/", raw_text="Rs. ?/", source="pdf_text"),
            "igst_payment": ExtractedField(value="UNKNOWN", raw_text="UNKNOWN", source="pdf_text"),
            "schemes_declared": ExtractedField(value="RoSCTL, DBK", raw_text="RoSCTL, DBK", source="pdf_text"),
            "items[0].hs_code": ExtractedField(value="6109", raw_text="6109", source="pdf_text"),
            "items[0].quantity": ExtractedField(value="ten", raw_text="ten", source="pdf_text"),
        },
    )
    shipment = build_shipment(None, [bad_doc], shipment_id="bad_case")

    assert shipment.sb_date.value is None
    assert shipment.sb_date.raw_text == "not-a-date"
    assert shipment.fob_inr.value is None
    assert shipment.fob_inr.raw_text == "Rs. ?/"
    assert shipment.igst_payment.value is None
    assert shipment.schemes_declared.value == ["RoSCTL", "Drawback"]
    assert shipment.items[0].hs_code.value is None
    assert shipment.items[0].quantity.value is None


def test_t1_end_to_end_pdf_extraction_to_build_shipment_matches_expected():
    client = _oracle_client()
    t1_dir = ROOT / "data" / "testset" / "T1"
    docs = [extract_document(client, t1_dir / "docs" / f"{dt}.pdf", dt, shipment_id="T1") for dt in DOC_TYPES]
    shipment = build_shipment(None, docs, shipment_id="T1")

    rates = CsvRateRepository(ROOT / "data" / "rates")
    actual = evaluate(shipment, rates, today=date(2026, 12, 12))
    expected = json.loads((t1_dir / "expected.json").read_text(encoding="utf-8"))

    assert actual.rate_date == date.fromisoformat(expected["sb_date"])
    assert [f.model_dump(mode="json") for f in actual.findings] == expected["findings"]
    assert actual.totals.model_dump(mode="json") == expected["totals"]
    assert actual.totals_partial == expected["totals_partial"]

    actual_by_scheme = {inc.scheme: inc for inc in actual.incentives}
    for exp_inc in expected["incentives"]:
        got = actual_by_scheme[exp_inc["scheme"]]
        assert got.status == exp_inc["status"]
        assert got.reason_codes == exp_inc["reason_codes"]
        assert (str(got.amount) if got.amount is not None else None) == exp_inc["amount"]


def test_manual_shipment_canonical_user_edit_preserved():
    manual_ship = build_shipment(
        ShipmentCreate(
            product_desc="Cotton T-Shirts",
            hs_code="61091000",
            destination_country="GB",
            mode="sea",
            incoterm="FOB",
            fob_inr=Decimal("100000"),
        ),
        [],
        shipment_id="m1",
    )
    edited_ship = manual_ship.model_copy(
        update={
            "fob_inr": manual(Decimal("250000")).model_copy(update={"user_edited": True}),
        }
    )
    doc = _doc(
        "shipping_bill",
        {
            "fob_inr": ExtractedField(value="200000", raw_text="200000", source="pdf_text"),
            "exporter.name": ExtractedField(value="Test Exporter", raw_text="Test Exporter", source="pdf_text"),
        },
    )
    rebuilt = build_shipment(edited_ship, [doc])
    assert rebuilt.fob_inr.value == Decimal("250000")
    assert rebuilt.fob_inr.user_edited is True
    assert rebuilt.exporter.name.value == "Test Exporter"
