"""Unit tests for backend/app/normalise/normalisers.py (synthetic data only)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

import pytest

from app.normalise.normalisers import (
    hs_chapter,
    hs_match_level,
    normalise_currency,
    normalise_hs,
    normalise_incoterm,
    normalise_party_name,
    normalise_text,
    normalise_uqc,
    parse_date,
    parse_decimal,
    round_money,
    round_weight,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("123456.50", Decimal("123456.50")),
        ("1,23,456.50", Decimal("123456.50")),  # Indian grouping
        ("12,34,56,789.00", Decimal("123456789.00")),  # Indian crore grouping
        ("123,456.50", Decimal("123456.50")),  # Western grouping
        ("₹ 1,23,456.50", Decimal("123456.50")),
        ("Rs. 1,23,456/-", Decimal("123456")),
        ("INR 45,000.75", Decimal("45000.75")),
        ("$1,250.00", Decimal("1250.00")),
        ("USD 1,250.00", Decimal("1250.00")),
        ("1,250.00 EUR", Decimal("1250.00")),
        ("(1,23,456.50)", Decimal("-123456.50")),
        ("(₹1,23,456.50)", Decimal("-123456.50")),
        ("₹(500.25)", Decimal("-500.25")),
        ("USD (1,000.00)", Decimal("-1000.00")),
        ("-₹ 2,500.00", Decimal("-2500.00")),
        ("+1,000.5", Decimal("1000.5")),
        (".50", Decimal("0.50")),
        ("(0.00)", Decimal("0.00")),
        (0, Decimal("0")),
        (42, Decimal("42")),
        (Decimal("99.95"), Decimal("99.95")),
    ],
)
def test_parse_decimal_valid(raw: str | int | Decimal, expected: Decimal) -> None:
    result = parse_decimal(raw)
    assert isinstance(result, Decimal)
    assert result == expected


def test_parse_decimal_rejects_float_and_bad_types() -> None:
    with pytest.raises(TypeError):
        parse_decimal(12.34)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        parse_decimal(True)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        parse_decimal(None)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "   ",
        "N/A",
        "NaN",
        "Infinity",
        "1,,234",
        ",123",
        "123,",
        "1,2,3",
        "1.2,3",
        "12 34",
        "(-100)",
        "₹",
        "USD",
    ],
)
def test_parse_decimal_invalid_strings(bad: str) -> None:
    with pytest.raises(ValueError):
        parse_decimal(bad)


def test_parse_decimal_rejects_non_finite_decimal() -> None:
    with pytest.raises(ValueError):
        parse_decimal(Decimal("NaN"))
    with pytest.raises(ValueError):
        parse_decimal(Decimal("Infinity"))


def test_round_money_half_up() -> None:
    assert round_money("12.345") == Decimal("12.35")
    assert round_money("12.344") == Decimal("12.34")
    assert round_money("12.355") == Decimal("12.36")  # half-up, not half-even
    assert round_money("-12.345") == Decimal("-12.35")
    assert round_money("₹ 1,23,456.789") == Decimal("123456.79")
    assert round_money(10) == Decimal("10.00")

    with pytest.raises(TypeError):
        round_money(12.345)  # type: ignore[arg-type]


def test_round_weight_3dp() -> None:
    assert round_weight("10.1235") == Decimal("10.124")
    assert round_weight("10.1234") == Decimal("10.123")
    assert round_weight(5) == Decimal("5.000")

    with pytest.raises(TypeError):
        round_weight(1.2345)  # type: ignore[arg-type]


def test_hs_normalise_chapter_and_match_level() -> None:
    assert normalise_hs("1234.56.78") == "12345678"
    assert normalise_hs("1234 56 78") == "12345678"
    assert normalise_hs("1234-56-78") == "12345678"
    assert normalise_hs("123456") is None
    assert normalise_hs("1234.56.7A") is None
    assert normalise_hs(None) is None

    assert hs_chapter("1234.56.78") == "12"
    assert hs_chapter("0102 03 04") == "01"
    assert hs_chapter("123456") is None
    assert hs_chapter(None) is None

    assert hs_match_level("1234.56.78", "1234 56 78") == "exact"
    assert hs_match_level("1234.56.78", "1234.56.99") == "six_digit_only"
    assert hs_match_level("1234.56.78", "1234.77.78") == "different"
    assert hs_match_level("1234.56.78", "9988.77.66") == "different"
    assert hs_match_level("123456", "12345678") == "unknown"
    assert hs_match_level(None, "12345678") == "unknown"


def test_normalise_currency() -> None:
    assert normalise_currency(" usd ") == "USD"
    assert normalise_currency("inr") == "INR"
    assert normalise_currency("US") is None
    assert normalise_currency("123") is None
    assert normalise_currency(None) is None


def test_normalise_incoterm() -> None:
    assert normalise_incoterm("fob") == "FOB"
    assert normalise_incoterm(" F.O.B. ") == "FOB"
    assert normalise_incoterm("CIF Hamburg") == "CIF"
    assert normalise_incoterm("dat") is None
    assert normalise_incoterm("") is None
    assert normalise_incoterm(None) is None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("PCS", "NOS"),
        ("pieces", "NOS"),
        ("Piece", "NOS"),
        ("pcs.", "NOS"),
        ("NO", "NOS"),
        ("nos", "NOS"),
        ("units", "NOS"),
        ("kg", "KGS"),
        ("KGS", "KGS"),
        ("kilograms", "KGS"),
        ("kg.", "KGS"),
        ("gm", "GMS"),
        ("grams", "GMS"),
        ("mt", "MTS"),
        ("tonnes", "MTS"),
        ("mtr", "MTR"),
        ("meters", "MTR"),
        ("sq.m", "SQM"),
        ("sqm", "SQM"),
        ("doz", "DOZ"),
        ("dozen", "DOZ"),
        ("prs", "PRS"),
        ("pairs", "PRS"),
        ("drm", "DRM"),  # unknown unit preserved uppercased, not converted
    ],
)
def test_normalise_uqc(raw: str, expected: str) -> None:
    assert normalise_uqc(raw) == expected


def test_normalise_uqc_none_and_no_conversion() -> None:
    assert normalise_uqc(None) is None
    assert normalise_uqc("   ") is None
    # No unit conversion: grams stay GMS, dozens stay DOZ.
    assert normalise_uqc("grams") != normalise_uqc("kg")
    assert normalise_uqc("dozen") != normalise_uqc("pcs")


def test_normalise_text() -> None:
    assert (
        normalise_text("  Cotton\u00a0T\u2013Shirts \n\t Size  M ")
        == "cotton t-shirts size m"
    )
    assert normalise_text("\u201cQuoted\u201d \ufb01le") == '"quoted" file'
    assert normalise_text(None) == ""
    assert normalise_text("") == ""


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("Müller Bekleidung GmbH", "Muller Bekleidung"),
        ("Acme Textiles Pvt. Ltd.", "ACME TEXTILES PRIVATE LIMITED"),
        ("Northwind Trading L.L.C.", "Northwind Trading LLC"),
        ("Société Générale S.A.", "Societe Generale SA"),
        ("Kranz & Co. KG", "Kranz GmbH & Co. KG"),
        ("Beta Engineering Pty. Ltd.", "BETA ENGINEERING"),
    ],
)
def test_normalise_party_name_equivalence(a: str, b: str) -> None:
    assert normalise_party_name(a) == normalise_party_name(b)


def test_normalise_party_name_edges() -> None:
    assert normalise_party_name("Müller Bekleidung GmbH") == "muller bekleidung"
    assert normalise_party_name("Limited") == "limited"
    assert normalise_party_name(None) == ""
    assert normalise_party_name("   ") == ""
    assert normalise_party_name("...") == ""


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("01/02/2026", date(2026, 2, 1)),  # day-first!
        ("5/1/2026", date(2026, 1, 5)),
        ("30-04-2026", date(2026, 4, 30)),
        ("30.04.2026", date(2026, 4, 30)),
        ("12/12/26", date(2026, 12, 12)),
        ("2026-01-05", date(2026, 1, 5)),  # ISO
        ("2026/01/05", date(2026, 1, 5)),
        ("2026-12-31T23:59:59+05:30", date(2026, 12, 31)),
        ("12 Dec 2026", date(2026, 12, 12)),
        ("12th December, 2026", date(2026, 12, 12)),
        ("1st Sept 2025", date(2025, 9, 1)),
        ("Dec 12, 2026", date(2026, 12, 12)),
        ("December 12 2026", date(2026, 12, 12)),
        ("2026-Dec-12", date(2026, 12, 12)),
        (date(2026, 6, 15), date(2026, 6, 15)),
        (datetime(2026, 6, 15, 14, 30), date(2026, 6, 15)),
    ],
)
def test_parse_date_valid(raw: str | date | datetime, expected: date) -> None:
    assert parse_date(raw) == expected


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "   ",
        "02/13/2026",  # month-first rejected because parser is day-first
        "31/02/2026",
        "2026-13-01",
        "not a date",
    ],
)
def test_parse_date_invalid_strings(bad: str) -> None:
    with pytest.raises(ValueError):
        parse_date(bad)


def test_parse_date_invalid_type() -> None:
    with pytest.raises(TypeError):
        parse_date(20261212)  # type: ignore[arg-type]
