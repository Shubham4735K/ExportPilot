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
        ("MM-FOB-001", "E3", {}),
        ("CMP-IEC-001", "T1", {"docs": {"shipping_bill": {"exporter.iec": None}}, "exporter.iec": None}),
        ("CMP-IEC-001", "T1", {"docs": {"shipping_bill": {"exporter.iec": "AAPFR8765K"}}}),  # differs
        ("CMP-GSTIN-001", "E5", {}),
        ("CMP-AD-001", "E5", {}),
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
    ],
)
def test_normalisation_prevents_false_positives(make_case, repo, rule, docs):
    assert rule not in rule_ids(make_case("T1", docs=docs), repo)


def test_fob_reconciled_cif_is_clean(make_case, repo):
    assert "MM-FOB-001" not in rule_ids(make_case("E3", docs={"shipping_bill": {"fob_fc": "47500.00"}}), repo)


def test_different_currencies_skip_value_comparison(make_case, repo):
    s = make_case("T1", docs={"purchase_order": {"currency": "EUR", "invoice_value": "1"}})
    assert "MM-VAL-001" not in rule_ids(s, repo)


def test_findings_sorted_blockers_first(make_case, repo):
    sev = [f.severity for f in evaluate(make_case("E5"), repo, today=TODAY).findings]
    assert sev == ["blocker", "blocker", "warning"]  # CMP-AD-001 is a warning


# Checks the corpus does not support must not fire (CLAUDE.md rule 4; extraction_gaps G15, G16).
# CMP-LUT-001: Notification 37/2017-CT + Circular 8/8/2017-GST
def test_lut_missing_fires(make_case, repo):
    assert rule_ids(make_case("T5"), repo) == ["CMP-LUT-001"]  # neither IGST paid nor LUT


def test_lut_without_reference_fires(make_case, repo):
    s = make_case("T1", docs={"shipping_bill": {"lut_ref": None}}, lut_ref=None)
    assert "CMP-LUT-001" in rule_ids(s, repo)


@pytest.mark.parametrize("kwargs", [{}, {"igst_payment": "IGST_PAID", "lut_ref": None}])
def test_lut_or_igst_is_clean(make_case, repo, kwargs):
    assert "CMP-LUT-001" not in rule_ids(make_case("T1", **kwargs), repo)


def test_no_incoterm_finding_without_corpus_basis(make_case, repo):
    assert rule_ids(make_case("T1", docs={"purchase_order": {"incoterm": "CIF"}}), repo) == []


def test_no_gstin_format_finding_without_corpus_basis(make_case, repo):
    assert rule_ids(make_case("T1", docs={"shipping_bill": {"exporter.gstin": "33AAACK4321M1ZX"}},
                              **{"exporter.gstin": "33AAACK4321M1ZX"}), repo) == []  # fmt: skip


# CMP-CLAIM-001: Customs PN 01/2021 + 34/2021, RoDTEP only
def test_rodtep_not_claimed_fires(make_case, repo):
    assert rule_ids(make_case("T4", schemes_declared=["Drawback"]), repo) == ["CMP-CLAIM-001"]


def test_rodtep_claimed_is_clean(make_case, repo):
    assert "CMP-CLAIM-001" not in rule_ids(make_case("T4"), repo)


def test_claim_rule_only_for_eligible_rodtep(make_case, repo):
    # T1: RoDTEP ineligible (RoSCTL exclusive); RoSCTL/Drawback undeclared are not checked (corpus is silent).
    assert "CMP-CLAIM-001" not in rule_ids(make_case("T1", schemes_declared=[]), repo)


def test_claim_rule_keeps_the_amount(make_case, repo):
    r = evaluate(make_case("T4", schemes_declared=["Drawback"]), repo, today=TODAY)
    assert {i.scheme: i.amount for i in r.incentives}["RoDTEP"] is not None


def test_every_finding_cites_the_corpus(make_case, repo):
    for case in ("T2", "T3", "E3", "E5"):
        for f in evaluate(make_case(case), repo, today=TODAY).findings:
            assert f.citations and all(c.source.endswith(".pdf") and c.quote for c in f.citations), f.rule_id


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
