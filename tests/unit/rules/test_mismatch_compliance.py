"""Mismatch and compliance rules: one positive and one negative case each."""

from __future__ import annotations

from datetime import date

import pytest

from app.models import ShipmentCreate
from app.normalise.build import shipment_from_manual
from app.rules.engine import evaluate

TODAY = date(2026, 12, 12)


def rule_ids(shipment, repo) -> list[str]:
    return [f.rule_id for f in evaluate(shipment, repo, today=TODAY).findings]


def test_clean_case_has_no_findings(make_case, repo):
    assert rule_ids(make_case("T1"), repo) == []


@pytest.mark.parametrize(
    ("rule", "case", "kwargs"),
    [
        ("MM-VAL-001", "T1", {"docs": {"purchase_order": {"invoice_value": "14000.00"}}}),
        ("MM-QTY-001", "T2", {}),
        ("MM-HS-001", "T3", {}),
        ("MM-WT-001", "T1", {"docs": {"packing_list": {"items[0].net_weight_kg": "1049"}}}),
        ("MM-CONS-001", "E5", {"ad_code": None}),
        ("MM-INCO-001", "T1", {"docs": {"purchase_order": {"incoterm": "CIF"}}}),
        ("MM-FOB-001", "E3", {}),
        ("CMP-IEC-001", "T1", {"docs": {"shipping_bill": {"exporter.iec": "AAACK43"}}}),
        ("CMP-GSTIN-001", "E5", {}),
        ("CMP-AD-001", "E5", {}),
        ("CMP-LUT-001", "T5", {}),
        ("CMP-LUT-001", "T1", {"docs": {"shipping_bill": {"lut_ref": None}}, "lut_ref": None}),
        ("CMP-CLAIM-001", "T4", {"schemes_declared": ["Drawback"]}),
    ],
)
def test_rule_fires(make_case, repo, rule, case, kwargs):
    docs = kwargs.pop("docs", None)
    assert rule in rule_ids(make_case(case, docs=docs, **kwargs), repo)


@pytest.mark.parametrize(
    ("rule", "docs"),
    [
        ("MM-CONS-001", {"shipping_bill": {"consignee.name": "NORDWIND TEXTILHANDEL"}}),  # case + legal suffix
        ("MM-QTY-001", {"packing_list": {"items[0].quantity": "5,000", "items[0].uqc": "Pieces"}}),  # format + alias
        ("MM-HS-001", {"invoice": {"items[0].hs_code": "6109.10.00"}}),  # dots
        ("MM-INCO-001", {"purchase_order": {"incoterm": " fob "}}),  # case + spaces
    ],
)
def test_normalisation_prevents_false_positives(make_case, repo, rule, docs):
    assert rule not in rule_ids(make_case("T1", docs=docs), repo)


def test_fob_reconciled_cif_is_clean(make_case, repo):
    assert "MM-FOB-001" not in rule_ids(make_case("E3", docs={"shipping_bill": {"fob_fc": "47500.00"}}), repo)


def test_different_currencies_skip_value_comparison(make_case, repo):
    s = make_case("T1", docs={"purchase_order": {"currency": "EUR", "invoice_value": "1"}})
    assert "MM-VAL-001" not in rule_ids(s, repo)


def test_claim_declared_is_clean(make_case, repo):
    assert "CMP-CLAIM-001" not in rule_ids(make_case("T4"), repo)


def test_findings_sorted_blockers_first(make_case, repo):
    s = make_case("E5", schemes_declared=["Drawback"])  # adds a CMP-CLAIM warning to three blockers
    sev = [f.severity for f in evaluate(s, repo, today=TODAY).findings]
    assert sev == sorted(sev, key=["blocker", "warning", "info"].index) and "warning" in sev


def test_manual_mode_runs_no_document_checks(repo):
    s = shipment_from_manual(ShipmentCreate(product_desc="T-shirts", hs_code="61091000", destination_country="DE",
                                            mode="sea", incoterm="FOB", fob_inr="1250000", quantity="5000",
                                            uqc="PCS", sb_date=date(2026, 11, 16)))  # fmt: skip
    result = evaluate(s, repo, today=TODAY)
    assert result.findings == []
    assert result.totals.total == 100000


def test_manual_mode_without_date_uses_today(repo):
    s = shipment_from_manual(ShipmentCreate(product_desc="Yarn", hs_code="52051110", destination_country="BD",
                                            mode="sea", incoterm="FOB", fob_inr="2800000", quantity="10000",
                                            uqc="KGS"))  # fmt: skip
    result = evaluate(s, repo, today=date(2026, 11, 20))
    assert result.rate_date == date(2026, 11, 20)
    assert {i.scheme: i.status for i in result.incentives}["RoDTEP"] == "eligible"
