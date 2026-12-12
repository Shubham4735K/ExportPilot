"""Validators and normalisers (synthetic values only)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.normalise.validators import (
    is_hs8,
    normalise_amount,
    normalise_hs,
    normalise_party_name,
    normalise_uqc,
    parse_decimal,
)


def test_hs_normalisation():
    assert normalise_hs("6109.10.00") == "61091000"
    assert normalise_hs(" 6109 10 00 ") == "61091000"
    assert is_hs8("61091000") and not is_hs8("610910") and not is_hs8(None)


@pytest.mark.parametrize(("raw", "uqc"), [("PCS", "Piece"), ("pcs", "Piece"), ("KGS", "Kg"), ("NOS", "u"),
                                          ("SQM", "m2"), ("MTR", "m"), ("BALE", "BALE")])  # fmt: skip
def test_uqc_aliases(raw, uqc):
    assert normalise_uqc(raw) == uqc


@pytest.mark.parametrize(
    ("a", "b"),
    [("Nordwind Textilhandel GmbH", "NORDWIND TEXTILHANDEL"), ("Kaveri Knit Exports Pvt. Ltd.", "kaveri knit exports"),
     ("Gulf Water Systems Co", "Gulf Water Systems")],
)  # fmt: skip
def test_party_names_match_after_normalisation(a, b):
    assert normalise_party_name(a) == normalise_party_name(b)


def test_different_parties_do_not_match():
    assert normalise_party_name("Nordic Valve Systems AB") != normalise_party_name("Nordic Flow Systems AB")


def test_decimal_parsing_and_rounding():
    assert parse_decimal("1,250,000.50") == Decimal("1250000.50")
    assert normalise_amount("47500") == normalise_amount("47500.004")
    assert parse_decimal("abc") is None
    with pytest.raises(TypeError):
        parse_decimal(1.5)
