"""Engine vs data/testset/*/expected.json: findings (exact set), incentive statuses, reasons and Decimal amounts."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.normalise.build import shipment_from_fixture
from app.rates import CsvRateRepository
from app.rules.engine import evaluate

ROOT = Path(__file__).resolve().parents[2]
TESTSET = ROOT / "data" / "testset"
CASES = sorted(p.name for p in TESTSET.iterdir() if (p / "expected.json").exists())
TODAY = date(2026, 12, 12)

pytestmark = pytest.mark.golden


@pytest.fixture(scope="module")
def repo() -> CsvRateRepository:
    return CsvRateRepository(ROOT / "data" / "rates")


def _load(case: str) -> tuple[dict, dict]:
    d = TESTSET / case
    return (json.loads((d / "shipment.json").read_text(encoding="utf-8")),
            json.loads((d / "expected.json").read_text(encoding="utf-8")))  # fmt: skip


@pytest.mark.parametrize("case", CASES)
def test_findings_match(case: str, repo: CsvRateRepository) -> None:
    fx, exp = _load(case)
    result = evaluate(shipment_from_fixture(fx), repo, today=TODAY)
    got = sorted((f.rule_id, f.severity, f.line_no if f.line_no is not None else -1) for f in result.findings)
    want = sorted((f["rule_id"], f["severity"], f["line_no"] if f["line_no"] is not None else -1)
                  for f in exp["findings"])  # fmt: skip
    assert got == want, "\n".join(f"{f.rule_id}: {f.detail}" for f in result.findings)


@pytest.mark.parametrize("case", CASES)
def test_incentives_match(case: str, repo: CsvRateRepository) -> None:
    fx, exp = _load(case)
    result = evaluate(shipment_from_fixture(fx), repo, today=TODAY)
    got = {(i.scheme, i.line_no): i for i in result.incentives}
    want = {(e["scheme"], e["line_no"]): e for e in exp["incentives"]}
    assert set(got) == set(want), f"scheme lines differ: got {sorted(got)} want {sorted(want)}"
    for key, e in want.items():
        g = got[key]
        ctx = f"{case} {key}: {g.trace}"
        assert g.status == e["status"], ctx
        assert g.reason_codes == e["reason_codes"], ctx
        if e["status"] == "eligible":
            assert g.basis == e["basis"], ctx
            assert g.amount is not None and g.amount == Decimal(e["amount"]), ctx
            assert [c.rate_row_id for c in g.components] == [c["rate_row_id"] for c in e["components"]], ctx
            for gc, ec in zip(g.components, e["components"], strict=True):
                assert gc.binding == ec["binding"], ctx
        else:
            assert g.amount is None, ctx


@pytest.mark.parametrize("case", CASES)
def test_totals_match(case: str, repo: CsvRateRepository) -> None:
    fx, exp = _load(case)
    result = evaluate(shipment_from_fixture(fx), repo, today=TODAY)
    for scheme in ("RoDTEP", "RoSCTL", "Drawback", "total"):
        assert getattr(result.totals, scheme) == Decimal(exp["totals"][scheme]), scheme
    assert result.totals_partial == exp["totals_partial"]


@pytest.mark.parametrize("case", CASES)
def test_deterministic(case: str, repo: CsvRateRepository) -> None:
    fx, _ = _load(case)
    a = evaluate(shipment_from_fixture(fx), repo, today=TODAY)
    b = evaluate(shipment_from_fixture(fx), repo, today=TODAY)
    assert a.inputs_hash == b.inputs_hash
    assert a.model_dump(exclude={"evaluated_at"}) == b.model_dump(exclude={"evaluated_at"})
