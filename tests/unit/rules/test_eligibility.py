"""Eligibility and amount rules: positive/negative per rule, date boundaries, refusals (CLAUDE.md rules 5-7)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.rules.engine import evaluate

TODAY = date(2026, 12, 12)


def lines(shipment, repo):
    return {i.scheme: i for i in evaluate(shipment, repo, today=TODAY).incentives}


class ExplodingRepo:
    """Any rate lookup fails the test: proves the horizon gate runs before lookups."""

    def __getattr__(self, name):
        raise AssertionError(f"rate repository was called ({name}) after the horizon")


# ------------------------------------------------------------------ horizon (CLAUDE.md rule 6)
def test_horizon_day_on_is_computed(make_case, repo):
    out = lines(make_case("T1", sb_date="2026-12-31"), repo)
    assert out["RoSCTL"].status == "eligible" and out["RoSCTL"].amount == Decimal("61250")


def test_horizon_day_after_returns_no_amount_and_no_lookup(make_case):
    out = lines(make_case("T1", sb_date="2027-01-01"), ExplodingRepo())
    assert {i.status for i in out.values()} == {"validity must be confirmed"}
    assert all(i.amount is None and i.reason_codes == ["HORIZON"] for i in out.values())


# ------------------------------------------------------------------ RoSCTL validity + exclusivity
@pytest.mark.parametrize("day", ["2026-09-30", "2026-10-01"])  # W3 end / W4 start: continuous
def test_rosctl_windows_are_continuous(make_case, repo, day):
    assert lines(make_case("T1", sb_date=day), repo)["RoSCTL"].status == "eligible"


def test_rosctl_before_first_window_has_no_rate(make_case, repo):
    out = lines(make_case("T1", sb_date="2020-12-31"), repo)
    assert out["RoSCTL"].status == "no rate found" and out["RoSCTL"].reason_codes == ["NO_VALID_WINDOW"]
    assert out["RoDTEP"].reason_codes != ["ROSCTL_EXCLUSIVE"]  # exclusivity needs a valid RoSCTL rate


def test_rosctl_excludes_rodtep_positive(make_case, repo):
    out = lines(make_case("T1"), repo)
    assert out["RoDTEP"].status == "ineligible" and out["RoDTEP"].reason_codes == ["ROSCTL_EXCLUSIVE"]


def test_rosctl_exclusivity_negative_other_textile_chapter(make_case, repo):
    out = lines(make_case("T4"), repo)  # Ch. 52 yarn
    assert "RoSCTL" not in out
    assert out["RoDTEP"].status == "eligible"


def test_rosctl_components_state_plus_central(make_case, repo):
    r = lines(make_case("T1"), repo)["RoSCTL"]
    assert [c.name for c in r.components] == ["state", "central"]
    assert r.components[1].cap_per_unit is None  # blank cap in Schedule 2 = no cap
    assert r.amount == sum(c.amount for c in r.components)


# ------------------------------------------------------------------ RoDTEP validity windows
@pytest.mark.parametrize(
    ("day", "status"),
    [
        ("2025-09-30", "no rate found"),  # before the first corpus window
        ("2025-10-01", "eligible"),  # W1 start
        ("2026-03-31", "eligible"),  # W1 end
        ("2026-04-01", "validity must be confirmed"),  # gap: 74/2025-26 not in corpus
        ("2026-09-30", "validity must be confirmed"),
        ("2026-10-01", "eligible"),  # W3 start
    ],
)
def test_rodtep_window_boundaries(make_case, repo, day, status):
    assert lines(make_case("T4", sb_date=day), repo)["RoDTEP"].status == status


# ------------------------------------------------------------------ RoDTEP exclusions and basis
def test_reexport_ineligible_positive(make_case, repo):
    assert lines(make_case("T5"), repo)["RoDTEP"].reason_codes == ["REEXPORT"]


def test_reexport_negative(make_case, repo):
    assert lines(make_case("T5", is_reexport=False, igst_payment="LUT"), repo)["RoDTEP"].status == "eligible"


def test_dfia_excludes_rodtep_and_drawback(make_case, repo):
    out = lines(make_case("T4", authorisations=["DFIA"]), repo)
    assert out["RoDTEP"].reason_codes == ["DFIA_OR_SAA"]
    assert out["Drawback"].reason_codes == ["DBK_AA_DFIA"]


def test_epcg_alone_does_not_exclude_rodtep(make_case, repo):
    out = lines(make_case("T4", authorisations=["EPCG"]), repo)
    assert out["RoDTEP"].status == "eligible" and out["RoDTEP"].basis == "4R"


def test_aa_uses_4re(make_case, repo):
    r = lines(make_case("E2"), repo)["RoDTEP"]
    assert r.basis == "4RE" and r.components[0].rate_row_id == "4RE-8075"


def test_no_4re_row_never_falls_back_to_4r(make_case, repo):
    r = lines(make_case("T4", authorisations=["SEZ"]), repo)["RoDTEP"]
    assert r.status == "no rate found" and r.reason_codes == ["NO_4RE_ROW"] and r.amount is None


def test_hs_not_in_schedule_has_no_rate_and_no_nearby_fallback(make_case, repo):
    r = lines(make_case("E4"), repo)["RoDTEP"]
    assert r.status == "no rate found" and r.reason_codes == ["NO_RATE_ROW"]
    near = lines(make_case("T4", **{"items.0.hs_code": "52051119"}), repo)  # one digit off a real 4R line
    assert near["RoDTEP"].status == "no rate found"


# ------------------------------------------------------------------ Drawback
def test_drawback_start_boundary(make_case, repo):
    assert lines(make_case("E5", sb_date="2023-10-30"), repo)["Drawback"].status == "eligible"
    before = lines(make_case("E5", sb_date="2023-10-29"), repo)["Drawback"]
    assert before.status == "no rate found" and before.reason_codes == ["NO_VALID_WINDOW"]


@pytest.mark.parametrize(("auth", "reason"), [(["AA"], "DBK_AA_DFIA"), (["EOU"], "DBK_EOU"), (["SEZ"], "DBK_SEZ")])
def test_drawback_not_applicable(make_case, repo, auth, reason):
    assert reason in lines(make_case("E5", authorisations=auth), repo)["Drawback"].reason_codes


def test_drawback_ignores_cenvat_flag(make_case, repo):
    a = lines(make_case("T4", cenvat_itc_availed=True), repo)["Drawback"].amount
    b = lines(make_case("T4", cenvat_itc_availed=False), repo)["Drawback"].amount
    assert a == b == Decimal("56000")


def test_reexport_drawback_needs_input(make_case, repo):
    assert lines(make_case("T5"), repo)["Drawback"].reason_codes == ["DBK_SECTION74_NOT_IN_CORPUS"]


# ------------------------------------------------------------------ amounts and refusals
def test_cap_binds(make_case, repo):
    r = lines(make_case("E1"), repo)["RoDTEP"]
    assert r.binding == "cap" and r.amount == Decimal("72000") and r.amount_by_rate == Decimal("90000")


def test_rate_binds(make_case, repo):
    r = lines(make_case("T4"), repo)["RoDTEP"]
    assert r.binding == "rate" and r.amount == Decimal("95200")


def test_cap_unit_mismatch_returns_no_amount(make_case, repo):
    r = lines(make_case("T4", **{"items.0.uqc": "MTR"}), repo)["RoDTEP"]  # cap is per Kg
    assert r.status == "needs input" and r.reason_codes == ["CAP_UNIT_MISMATCH"]
    assert r.amount is None and r.amount_by_rate == Decimal("95200")


def test_missing_fob_needs_input(make_case, repo):
    r = lines(make_case("T4", **{"items.0.fob_inr": None}), repo)["RoDTEP"]
    assert r.status == "needs input" and r.reason_codes == ["MISSING_FOB"] and r.amount is None


def test_missing_sb_date_in_document_mode(make_case, repo):
    out = lines(make_case("T4", sb_date=None), repo)
    assert all(i.reason_codes == ["MISSING_SB_DATE"] for i in out.values())


def test_invalid_hs_needs_input(make_case, repo):
    out = lines(make_case("T4", **{"items.0.hs_code": "520511"}), repo)
    assert all(i.reason_codes == ["INVALID_HS"] for i in out.values())


def test_hs_conflict_positive_and_negative(make_case, repo):
    assert lines(make_case("T3"), repo)["Drawback"].reason_codes == ["HS_CONFLICT"]
    assert (
        lines(make_case("T3", docs={"shipping_bill": {"items[0].hs_code": "63022100"}}), repo)["Drawback"].status
        == "eligible"
    )


def test_unmapped_hs_has_no_air_item(make_case, repo):
    out = lines(make_case("T1", **{"items.0.hs_code": "61099090"}), repo)
    assert out["RoSCTL"].reason_codes == ["NO_AIR_MAPPING"]
    assert out["Drawback"].reason_codes == ["NO_AIR_MAPPING"]


def test_every_eligible_line_cites_the_corpus(make_case, repo):
    for line in lines(make_case("T1"), repo).values():
        if line.status == "eligible":
            assert line.citations and all(c.source and c.page and c.quote for c in line.citations)
            assert all(c.provenance.verified_by for c in line.components)


def test_dotted_canonical_hs_is_not_a_conflict(make_case, repo):
    """The canonical HS is normalised like the per-document values: dots alone never raise HS_CONFLICT."""
    base = make_case("T4")
    plain = lines(base, repo)
    dotted = base.model_copy(deep=True)
    hs = dotted.items[0].hs_code.value
    dotted.items[0].hs_code.value = f"{hs[:4]}.{hs[4:6]}.{hs[6:]}"
    out = lines(dotted, repo)
    assert all("HS_CONFLICT" not in i.reason_codes for i in out.values())
    assert {s: (i.status, i.amount) for s, i in out.items()} == {s: (i.status, i.amount) for s, i in plain.items()}
