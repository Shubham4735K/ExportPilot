"""API contract (SPEC §7): status codes, shapes, error envelope, OpenAPI snapshot."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_extraction_client, get_retriever, get_store
from app.extraction import SPECS
from app.llm import FakeProvider, ProviderChain
from app.main import app
from app.models import DOC_TYPES
from app.retrieval import Chunk, HashedNgramEmbedder, InMemoryHybridRetriever

ROOT = Path(__file__).resolve().parents[2]
API = "/api/v1"
T_SHIRTS = {"product_desc": "Cotton knitted T-shirts", "hs_code": "6109.10.00", "destination_country": "DE",
            "mode": "sea", "incoterm": "FOB", "fob_inr": "1250000", "quantity": "5000", "uqc": "PCS",
            "sb_date": "2026-11-16", "schemes_declared": ["RoSCTL", "Drawback"]}  # fmt: skip


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("EXPORTPILOT_DATA_DIR", str(ROOT / "data"))
    get_store().clear()
    app.dependency_overrides.clear()
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    get_store().clear()


@pytest.fixture
def ask_client(client):
    chunks = [
        Chunk(
            id=1,
            chunk_key="rosctl-ext:p160:000",
            source_doc="RoSCTL/Extension875GI.pdf",
            scheme="RoSCTL",
            schemes=["RoSCTL", "RoDTEP"],
            section_path="Extension875GI > Continuation",
            page_from=160,
            page_to=160,
            text=(
                "Continue the RoSCTL scheme for apparel and garments under Chapter 61 and 62 "
                "and made-ups under Chapter 63 in exclusion of RoDTEP for these Chapters."
            ),
        ),
        Chunk(
            id=2,
            chunk_key="gst-lut:p3:000",
            source_doc="GST/master-circular-8-8-2017-GST-lut-bond.pdf",
            scheme="GST",
            schemes=["GST"],
            section_path="Circular 8/8/2017-GST > LUT",
            page_from=3,
            page_to=3,
            text="As LUT or bond is an a priori requirement for export without payment of integrated tax.",
        ),
    ]
    retriever = InMemoryHybridRetriever(chunks, embedder=HashedNgramEmbedder())
    app.dependency_overrides[get_retriever] = lambda: retriever
    return client


def test_health(client):
    body = client.get(f"{API}/health").json()
    assert body["status"] == "ok" and body["validity_horizon"] == "2026-12-31" and body["rules"] > 0


def test_manual_flow(client):
    r = client.post(f"{API}/shipments", json=T_SHIRTS)
    assert r.status_code == 201
    sid = r.json()["id"]
    assert client.get(f"{API}/shipments/{sid}").json()["items"][0]["hs_code"]["value"] == "61091000"
    ev = client.post(f"{API}/shipments/{sid}/evaluate").json()
    assert ev["totals"]["total"] == "100000.000"  # money is a JSON string, never a number
    assert {i["scheme"]: i["status"] for i in ev["incentives"]} == {
        "RoSCTL": "eligible", "RoDTEP": "ineligible", "Drawback": "eligible"}  # fmt: skip
    listed = client.get(f"{API}/shipments").json()
    assert listed[0]["status"] == "evaluated" and listed[0]["est_total_inr"] == "100000.000"


def test_patch_then_reevaluate_after_horizon(client):
    sid = client.post(f"{API}/shipments", json=T_SHIRTS).json()["id"]
    client.patch(f"{API}/shipments/{sid}", json={"sb_date": "2027-01-05"})
    ev = client.post(f"{API}/shipments/{sid}/evaluate").json()
    assert {i["status"] for i in ev["incentives"]} == {"validity must be confirmed"}
    assert all(i["amount"] is None for i in ev["incentives"])


def test_checklist(client):
    sid = client.post(f"{API}/shipments", json=T_SHIRTS).json()["id"]
    items = client.get(f"{API}/shipments/{sid}/checklist").json()
    assert [c["doc_type"] for c in items] == ["invoice", "packing_list", "shipping_bill", "bill_of_lading",
                                              "purchase_order", "lut", "rodtep_declaration"]  # fmt: skip
    assert all(c["citations"] for c in items)  # every item cites the corpus
    assert {c["doc_type"]: c["status"] for c in items}["bill_of_lading"] == "not uploadable"


def test_demo_case_and_findings(client):
    assert client.post(f"{API}/demo/testset/E5").status_code == 201
    ev = client.post(f"{API}/shipments/demo-e5/evaluate").json()
    assert sorted(f["rule_id"] for f in ev["findings"]) == ["CMP-AD-001", "CMP-GSTIN-001", "MM-CONS-001"]
    assert all(f["evidence"] for f in ev["findings"])


def test_rates_lookup(client):
    body = client.get(f"{API}/rates/lookup", params={"hs": "6109.10.00", "date": "2026-11-16"}).json()
    assert body["air_items"] == {"rosctl": "610901", "drawback": "610901"}
    assert {r["row_id"] for r in body["rates"]} == {"RS1-610901", "RS2-610901", "DBK-610901"}
    assert all(r["provenance"]["verified_by"] for r in body["rates"])


def test_document_upload_flow(client):
    sid = client.post(f"{API}/shipments", json=T_SHIRTS).json()["id"]
    r = client.post(f"{API}/shipments/{sid}/documents", data={"doc_type": "invoice"},
                    files={"file": ("inv.pdf", b"%PDF-1.4 synthetic", "application/pdf")})  # fmt: skip
    assert r.status_code == 202
    doc_id = r.json()["document_id"]
    doc = client.get(f"{API}/documents/{doc_id}").json()
    assert doc["status"] == "failed" and doc["warnings"]  # extraction not wired yet: visible, not silent
    edited = client.patch(f"{API}/documents/{doc_id}/fields", json={"items[0].quantity": "4800"}).json()
    assert edited["fields"]["items[0].quantity"]["user_edited"] is True
    assert client.get(f"{API}/documents/{doc_id}/file").content == b"%PDF-1.4 synthetic"
    status = {c["doc_type"]: c["status"] for c in client.get(f"{API}/shipments/{sid}/checklist").json()}
    assert status["invoice"] == "uploaded"


def _oracle_extraction_client() -> ProviderChain:
    titles = {spec.title: doc_type for doc_type, spec in SPECS.items()}

    def oracle(system: str, prompt: str) -> str:
        text = prompt.split("Document text:\n", 1)[1]
        lines = [ln for ln in text.splitlines() if ln and not ln.startswith("[page")]
        doc_type = next(titles[ln] for ln in lines if ln in titles)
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


def test_t1_documents_end_to_end_b8(client):
    app.dependency_overrides[get_extraction_client] = _oracle_extraction_client
    sid = client.post(f"{API}/shipments", json=T_SHIRTS).json()["id"]
    doc_ids = {}
    for doc_type in DOC_TYPES:
        pdf_bytes = (ROOT / "data" / "testset" / "T1" / "docs" / f"{doc_type}.pdf").read_bytes()
        r = client.post(
            f"{API}/shipments/{sid}/documents",
            data={"doc_type": doc_type},
            files={"file": (f"{doc_type}.pdf", pdf_bytes, "application/pdf")},
        )
        assert r.status_code == 202 and r.json()["status"] == "extracted"
        doc_ids[doc_type] = r.json()["document_id"]

    checklist_status = {c["doc_type"]: c["status"] for c in client.get(f"{API}/shipments/{sid}/checklist").json()}
    for doc_type in DOC_TYPES:
        assert checklist_status[doc_type] == "extracted"

    ev = client.post(f"{API}/shipments/{sid}/evaluate").json()
    expected = json.loads((ROOT / "data" / "testset" / "T1" / "expected.json").read_text(encoding="utf-8"))
    assert ev["totals"]["total"] == expected["totals"]["total"]
    assert [f["rule_id"] for f in ev["findings"]] == [f["rule_id"] for f in expected["findings"]]

    # User edit via PATCH /documents/{id}/fields updates the rebuilt shipment on re-evaluation
    patched = client.patch(f"{API}/documents/{doc_ids['packing_list']}/fields", json={"items[0].quantity": "4800"})
    assert patched.status_code == 200
    ev2 = client.post(f"{API}/shipments/{sid}/evaluate").json()
    assert any(f["rule_id"] == "MM-QTY-001" for f in ev2["findings"])


def test_ask_grounded_and_general(ask_client):
    general = ask_client.post(f"{API}/ask", json={"question": "Is LUT required for export without integrated tax?"})
    assert general.status_code == 200
    gbody = general.json()
    assert gbody["grounded"] is True
    assert gbody["citations"] and gbody["citations"][0]["source_doc"] == "GST/master-circular-8-8-2017-GST-lut-bond.pdf"

    sid = ask_client.post(f"{API}/shipments", json=T_SHIRTS).json()["id"]
    # Asking without calling /evaluate first triggers evaluation automatically and grounds facts.
    r = ask_client.post(f"{API}/ask", json={"question": "Why can't I claim RoDTEP on this?", "shipment_id": sid})
    assert r.status_code == 200
    body = r.json()
    assert body["grounded"] is True
    assert any("RoDTEP: ineligible (ROSCTL_EXCLUSIVE)" in f for f in body["verified_facts"])
    assert body["citations"] and body["citations"][0]["chunk_id"] == 1


@pytest.mark.parametrize(
    ("method", "path", "body", "status", "code"),
    [
        ("get", "/shipments/missing", None, 404, "NOT_FOUND"),
        ("post", "/shipments", {**T_SHIRTS, "fob_inr": 1250000.5}, 422, "VALIDATION"),
        ("post", "/shipments", {**T_SHIRTS, "hs_code": "6109"}, 422, "VALIDATION"),
        ("get", "/rates/lookup?hs=6109&date=2026-11-16", None, 422, "VALIDATION"),
        ("post", "/ask", {"question": "why?", "shipment_id": "missing"}, 404, "NOT_FOUND"),
        ("get", "/shipments/missing/report.pdf", None, 404, "NOT_FOUND"),
        ("post", "/demo/testset/Z9", None, 404, "NOT_FOUND"),
    ],
)
def test_error_envelope(client, method, path, body, status, code):
    r = getattr(client, method)(API + path, **({"json": body} if body is not None else {}))
    assert r.status_code == status
    assert r.json()["error"]["code"] == code and "message" in r.json()["error"]


def test_openapi_snapshot_is_current(client):
    """docs/openapi.json is what the frontend codes against. Regenerate: python scripts/export_openapi.py"""
    committed = json.loads((ROOT / "docs" / "openapi.json").read_text(encoding="utf-8"))
    assert client.get("/openapi.json").json() == committed


@pytest.mark.parametrize("field", ["label", "authorisations", "is_reexport"])
def test_patch_null_on_required_field_is_422_not_500(client, field):
    sid = client.post(f"{API}/shipments", json=T_SHIRTS).json()["id"]
    r = client.patch(f"{API}/shipments/{sid}", json={field: None})
    assert r.status_code == 422 and r.json()["error"]["code"] == "VALIDATION"


def test_patch_null_on_optional_field_clears_it(client):
    sid = client.post(f"{API}/shipments", json=T_SHIRTS).json()["id"]
    r = client.patch(f"{API}/shipments/{sid}", json={"lut_ref": None})
    assert r.status_code == 200


@pytest.mark.parametrize("question", ["", "x" * 2001])
def test_ask_rejects_empty_or_oversized_question(client, question):
    r = client.post(f"{API}/ask", json={"question": question})
    assert r.status_code == 422


def test_upload_non_pdf_bytes_fails_cleanly(client):
    sid = client.post(f"{API}/shipments", json=T_SHIRTS).json()["id"]
    app.dependency_overrides[get_extraction_client] = lambda: ProviderChain([FakeProvider()])
    r = client.post(f"{API}/shipments/{sid}/documents", data={"doc_type": "invoice"},
                    files={"file": ("notes.pdf", b"this is not a pdf", "application/pdf")})  # fmt: skip
    assert r.status_code in (200, 201, 202) and r.json()["status"] == "failed"


def test_openapi_documents_413_on_upload_only(client):
    paths = client.get("/openapi.json").json()["paths"]
    upload = paths[f"{API}/shipments/{{shipment_id}}/documents"]["post"]["responses"]
    assert "413" in upload
    assert upload["413"]["content"]["application/json"]["schema"]["$ref"].endswith("/ErrorResponse")
    assert "413" not in paths[f"{API}/shipments"]["post"]["responses"]


def test_upload_one_byte_over_20_mib_is_413_too_large(client):
    sid = client.post(f"{API}/shipments", json=T_SHIRTS).json()["id"]
    provider = FakeProvider()
    app.dependency_overrides[get_extraction_client] = lambda: ProviderChain([provider])
    too_big = b"%PDF-1.4\n".ljust(20 * 1024 * 1024 + 1, b"0")
    r = client.post(f"{API}/shipments/{sid}/documents", data={"doc_type": "invoice"},
                    files={"file": ("big.pdf", too_big, "application/pdf")})  # fmt: skip
    assert r.status_code == 413
    assert r.json()["error"]["code"] == "TOO_LARGE"
    assert provider.calls == []  # rejected before extraction
