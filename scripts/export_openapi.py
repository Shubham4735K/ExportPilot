"""Write docs/openapi.json and data/api_examples/*.json (the frontend's contract and mock data).

Run after any change to app/models or app/api:   python scripts/export_openapi.py
tests/api/test_api.py fails if docs/openapi.json is stale.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

from app.api.deps import get_store  # noqa: E402
from app.main import app  # noqa: E402

API = "/api/v1"
EXAMPLES = ROOT / "data" / "api_examples"
T1_MANUAL = {"product_desc": "Cotton knitted T-shirts", "hs_code": "6109.10.00", "destination_country": "DE",
             "mode": "sea", "incoterm": "FOB", "fob_inr": "1250000", "quantity": "5000", "uqc": "PCS",
             "sb_date": "2026-11-16", "schemes_declared": ["RoSCTL", "Drawback"]}  # fmt: skip


def dump(path: Path, data: object) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main() -> int:
    get_store().clear()
    EXAMPLES.mkdir(parents=True, exist_ok=True)
    with TestClient(app) as c:
        dump(ROOT / "docs" / "openapi.json", c.get("/openapi.json").json())
        ex = {
            "health": c.get(f"{API}/health").json(),
            "shipments_create_request": T1_MANUAL,
        }
        created = c.post(f"{API}/shipments", json=T1_MANUAL).json()
        sid = created["id"]
        ex["shipments_create_response"] = created
        ex["checklist"] = c.get(f"{API}/shipments/{sid}/checklist").json()
        ex["evaluate_t1_manual"] = c.post(f"{API}/shipments/{sid}/evaluate").json()
        for case in ("T2", "E1", "E3", "E5", "X1"):
            c.post(f"{API}/demo/testset/{case}")
            ex[f"evaluate_{case.lower()}"] = c.post(f"{API}/shipments/demo-{case.lower()}/evaluate").json()
        ex["shipments_list"] = c.get(f"{API}/shipments").json()
        ex["rates_lookup_61091000"] = c.get(
            f"{API}/rates/lookup", params={"hs": "61091000", "date": "2026-11-16"}
        ).json()
        ex["error_not_found"] = c.get(f"{API}/shipments/missing").json()
    get_store().clear()
    # Shipment ids from manual create are random: normalise so the examples are stable in git.
    text = json.dumps(ex).replace(sid, "example-shipment-id")
    ex = json.loads(text)
    # inputs_hash covers the whole shipment, random id included, so it would change on every export too.
    ex["evaluate_t1_manual"]["inputs_hash"] = "example-inputs-hash"
    for name, data in ex.items():
        for key in ("evaluated_at", "updated_at"):
            if isinstance(data, dict) and key in data:
                data[key] = "2026-12-12T00:00:00Z"
            if isinstance(data, list):
                for row in data:
                    if isinstance(row, dict) and key in row:
                        row[key] = "2026-12-12T00:00:00Z"
        dump(EXAMPLES / f"{name}.json", data)
    print(f"wrote docs/openapi.json and {len(ex)} examples in data/api_examples/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
