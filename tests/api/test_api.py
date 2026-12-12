"""API contract (SPEC §7): status codes, shapes, error envelope, OpenAPI snapshot."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_retriever, get_store
from app.main import app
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
