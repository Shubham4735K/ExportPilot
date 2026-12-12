"""Pipeline tests on the real rendered PDFs (data/testset/*/docs) with a scripted 'perfect model'.

The oracle reads the document text out of the prompt and answers from its 'Label: value' lines, so these tests
check the plumbing (PDF text, schema, verification, field keys) for all 13 cases x 4 documents without any network.
Real-model accuracy is measured by scripts/eval_extraction.py."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.extraction import SPECS, extract_document
from app.llm import FakeProvider, ProviderChain, ProviderError
from app.models import DOC_TYPES
from app.normalise.build import _per_document

TESTSET = Path(__file__).resolve().parents[3] / "data" / "testset"
CASES = sorted(p.name for p in TESTSET.iterdir() if (p / "shipment.json").exists())
TITLES = {s.title: d for d, s in SPECS.items()}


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


def _client() -> ProviderChain:
    return ProviderChain([FakeProvider(oracle)])


@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("doc_type", DOC_TYPES)
def test_every_golden_pdf_extracts_the_expected_values(case, doc_type):
    fx = json.loads((TESTSET / case / "shipment.json").read_text())
    pdf = TESTSET / case / "docs" / f"{doc_type}.pdf"
    doc = extract_document(_client(), pdf, doc_type, shipment_id=case)
    assert doc.status == "extracted" and doc.doc_type == doc_type and doc.pages == 1
    expected = _per_document(fx)[doc_type]  # includes planted per-document overrides
    spec = SPECS[doc_type]
    wanted = [k for k in expected if k in doc.fields and (k in spec.header or k.split(".", 1)[-1] in spec.item)]
    assert wanted, "no comparable fields"
    for key in wanted:
        want, got = expected[key].value, doc.fields[key]
        assert (got.value or None) == (want or None), f"{case}/{doc_type}/{key}: {got.value!r} != {want!r}"
        if got.value is not None:
            assert got.verified_in_source and got.confidence >= 0.9, f"{case}/{doc_type}/{key} unverified"
    assert not [w for w in doc.warnings if "could not be matched" in w]


def test_planted_quantity_override_is_kept_per_document():
    inv = extract_document(_client(), TESTSET / "T2" / "docs" / "invoice.pdf", "invoice")
    pl = extract_document(_client(), TESTSET / "T2" / "docs" / "packing_list.pdf", "packing_list")
    assert inv.fields["items[0].quantity"].value == "3000"
    assert pl.fields["items[0].quantity"].value == "2900"


def test_hallucinated_snippet_is_flagged_not_trusted():
    bad = json.dumps({"header": {"incoterm": {"value": "CIF", "snippet": "Incoterm: CIF", "confidence": 0.99}}})
    doc = extract_document(ProviderChain([FakeProvider([bad])]), TESTSET / "T1" / "docs" / "invoice.pdf", "invoice")
    f = doc.fields["incoterm"]
    assert f.value == "CIF" and not f.verified_in_source and f.confidence <= 0.3
    assert any("incoterm" in w for w in doc.warnings)


def test_llm_failure_gives_failed_document_for_manual_entry():
    client = ProviderChain([FakeProvider([ProviderError("down")])])
    doc = extract_document(client, TESTSET / "T1" / "docs" / "invoice.pdf", "invoice")
    assert doc.status == "failed" and doc.fields == {} and doc.warnings


def test_invalid_reply_twice_gives_failed_document():
    client = ProviderChain([FakeProvider(["not json", "still not json"])])
    doc = extract_document(client, TESTSET / "T1" / "docs" / "invoice.pdf", "invoice")
    assert doc.status == "failed"


def test_pdf_without_text_layer_is_reported(tmp_path):
    import pymupdf

    blank = tmp_path / "scan.pdf"
    d = pymupdf.open()
    d.new_page()
    d.save(blank)
    doc = extract_document(_client(), blank, "invoice")
    assert doc.status == "failed" and "No text layer" in doc.warnings[0]
