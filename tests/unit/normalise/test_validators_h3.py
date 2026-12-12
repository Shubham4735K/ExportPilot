"""Unit tests for backend/app/normalise/validators.py (synthetic data only)."""

from __future__ import annotations

import pytest

from app.normalise.validators import (
    INCOTERMS_2020,
    ValidationResult,
    gstin_checksum_char,
    gstin_pan,
    gstin_state_code,
    pan_consistent_with_iec,
    validate_ad_code,
    validate_currency,
    validate_gstin,
    validate_hs_code,
    validate_iec,
    validate_incoterm,
    validate_lut_igst,
)


def _make_synthetic_gstin(prefix14: str) -> str:
    """Build a synthetic 15-char GSTIN by appending the computed checksum character."""
    return prefix14 + gstin_checksum_char(prefix14)


def test_validation_result_bool_and_fields() -> None:
    ok_res = ValidationResult(ok=True)
    assert bool(ok_res) is True
    assert ok_res.reason == ""
    assert ok_res.message == ""

    bad_res = ValidationResult(ok=False, reason="MISSING", message="Field missing.")
    assert bool(bad_res) is False
    assert bad_res.reason == "MISSING"
    assert bad_res.message == "Field missing."


@pytest.mark.parametrize(
    "iec",
    [
        "ABCDE1234F",
        "0512345678",  # legacy synthetic numeric IEC
        "  abcde1234f  ",
        "A1B2C3D4E5",
    ],
)
def test_validate_iec_valid(iec: str) -> None:
    res = validate_iec(iec)
    assert res.ok is True
    assert bool(res) is True


@pytest.mark.parametrize(
    ("iec", "expected_reason"),
    [
        (None, "MISSING"),
        ("", "MISSING"),
        ("   ", "MISSING"),
        ("ABCDE1234", "INVALID_LENGTH"),
        ("ABCDE1234F1", "INVALID_LENGTH"),
        ("ABCDE-1234", "INVALID_FORMAT"),
        ("ABCDE 1234", "INVALID_FORMAT"),
        ("ABCDE1234É", "INVALID_FORMAT"),
    ],
)
def test_validate_iec_invalid(iec: str | None, expected_reason: str) -> None:
    res = validate_iec(iec)
    assert res.ok is False
    assert bool(res) is False
    assert res.reason == expected_reason


@pytest.mark.parametrize(
    "prefix14",
    [
        "27ABCDE1234F1Z",
        "33ZYXWV9876K2Z",
        "07PQRSX0001A9Z",
        "29LMNOP5678GZZ",
    ],
)
def test_validate_gstin_valid_synthetic(prefix14: str) -> None:
    gstin = _make_synthetic_gstin(prefix14)
    res = validate_gstin(gstin)
    assert res.ok is True
    assert bool(res) is True

    # Also accepts surrounding whitespace and lowercase input.
    assert validate_gstin(f"  {gstin.lower()}  ").ok is True


def test_validate_gstin_checksum_mismatch() -> None:
    valid = _make_synthetic_gstin("27ABCDE1234F1Z")
    wrong_char = "0" if valid[-1] != "0" else "1"
    bad = valid[:-1] + wrong_char
    res = validate_gstin(bad)
    assert res.ok is False
    assert res.reason == "INVALID_CHECKSUM"


def test_validate_gstin_state_code_00_invalid() -> None:
    bad = _make_synthetic_gstin("00ABCDE1234F1Z")
    res = validate_gstin(bad)
    assert res.ok is False
    assert res.reason == "INVALID_STATE_CODE"


@pytest.mark.parametrize(
    ("gstin", "expected_reason"),
    [
        (None, "MISSING"),
        ("", "MISSING"),
        ("   ", "MISSING"),
        ("27ABCDE1234F1Z", "INVALID_LENGTH"),
        ("27ABCDE1234F1Z50", "INVALID_LENGTH"),
        ("AAABCDE1234F1Z5", "INVALID_FORMAT"),  # non-digit state code
        ("27123451234F1Z5", "INVALID_FORMAT"),  # digits in first 5 PAN letters
        ("27ABCDE1234F0Z5", "INVALID_FORMAT"),  # 13th char cannot be '0'
        ("27ABCDE1234F1A5", "INVALID_FORMAT"),  # 14th char must be 'Z'
    ],
)
def test_validate_gstin_invalid_structure(
    gstin: str | None, expected_reason: str
) -> None:
    res = validate_gstin(gstin)
    assert res.ok is False
    assert res.reason == expected_reason


def test_gstin_helpers() -> None:
    gstin = _make_synthetic_gstin("27ABCDE1234F1Z")
    assert gstin_state_code(gstin) == "27"
    assert gstin_pan(gstin) == "ABCDE1234F"
    assert gstin_checksum_char(gstin) == gstin[-1]
    assert gstin_checksum_char(gstin[:14]) == gstin[-1]

    assert gstin_state_code(None) is None
    assert gstin_state_code("bad") is None
    assert gstin_pan(None) is None
    assert gstin_pan("bad") is None

    with pytest.raises(ValueError):
        gstin_checksum_char("27ABC")
    with pytest.raises(ValueError):
        gstin_checksum_char("27ABCDE1234F1!")


def test_pan_consistent_with_iec() -> None:
    gstin = _make_synthetic_gstin("27ABCDE1234F1Z")
    assert pan_consistent_with_iec(gstin, "ABCDE1234F") is True
    assert pan_consistent_with_iec(gstin, "  abcde1234f ") is True
    assert pan_consistent_with_iec(gstin, "ZZZZZ9999Z") is False

    # Cannot be judged cases -> None
    assert pan_consistent_with_iec(gstin, "0512345678") is None  # legacy numeric IEC
    assert pan_consistent_with_iec(gstin, None) is None
    assert pan_consistent_with_iec(gstin, "") is None
    assert pan_consistent_with_iec(None, "ABCDE1234F") is None
    assert pan_consistent_with_iec("invalid", "ABCDE1234F") is None
    assert pan_consistent_with_iec(gstin, "SHORT") is None


@pytest.mark.parametrize(
    "hs",
    [
        "12345678",
        "1234.56.78",
        "1234 56 78",
        "1234-56-78",
        " 12.34-56 78 ",
    ],
)
def test_validate_hs_code_valid(hs: str) -> None:
    assert validate_hs_code(hs).ok is True


@pytest.mark.parametrize(
    ("hs", "expected_reason"),
    [
        (None, "MISSING"),
        ("", "MISSING"),
        (" . - ", "MISSING"),
        ("123456", "INVALID_LENGTH"),
        ("1234567890", "INVALID_LENGTH"),
        ("1234.56.7A", "INVALID_FORMAT"),
        ("1234/56/78", "INVALID_FORMAT"),
    ],
)
def test_validate_hs_code_invalid(hs: str | None, expected_reason: str) -> None:
    res = validate_hs_code(hs)
    assert res.ok is False
    assert res.reason == expected_reason


def test_validate_ad_code() -> None:
    assert validate_ad_code("1234567").ok is True
    assert validate_ad_code("  AD001  ").ok is True
    assert validate_ad_code(None).reason == "MISSING"
    assert validate_ad_code("").reason == "MISSING"
    assert validate_ad_code("   ").reason == "MISSING"


@pytest.mark.parametrize("ccy", ["USD", "EUR", "INR", " gbp "])
def test_validate_currency_valid(ccy: str) -> None:
    assert validate_currency(ccy).ok is True


@pytest.mark.parametrize(
    ("ccy", "expected_reason"),
    [
        (None, "MISSING"),
        ("", "MISSING"),
        ("US", "INVALID_LENGTH"),
        ("USDD", "INVALID_LENGTH"),
        ("US1", "INVALID_FORMAT"),
        ("₹₹₹", "INVALID_FORMAT"),
    ],
)
def test_validate_currency_invalid(ccy: str | None, expected_reason: str) -> None:
    res = validate_currency(ccy)
    assert res.ok is False
    assert res.reason == expected_reason


@pytest.mark.parametrize("inco", sorted(INCOTERMS_2020))
def test_validate_incoterm_all_2020_valid(inco: str) -> None:
    assert len(INCOTERMS_2020) == 11
    assert validate_incoterm(inco).ok is True
    assert validate_incoterm(f" {inco.lower()} ").ok is True


@pytest.mark.parametrize(
    ("inco", "expected_reason"),
    [
        (None, "MISSING"),
        ("", "MISSING"),
        ("DAT", "INVALID_INCOTERM"),  # removed in Incoterms 2020
        ("DAF", "INVALID_INCOTERM"),
        ("FOO", "INVALID_INCOTERM"),
    ],
)
def test_validate_incoterm_invalid(inco: str | None, expected_reason: str) -> None:
    res = validate_incoterm(inco)
    assert res.ok is False
    assert res.reason == expected_reason


def test_validate_lut_igst() -> None:
    assert validate_lut_igst("LUT", "AD270426000001X").ok is True
    assert validate_lut_igst(" lut ", "LUT-2026-01").ok is True
    assert validate_lut_igst("IGST_PAID", None).ok is True
    assert validate_lut_igst("IGST_PAID", "").ok is True
    assert validate_lut_igst("igst paid").ok is True

    missing_lut = validate_lut_igst("LUT", None)
    assert missing_lut.ok is False
    assert missing_lut.reason == "MISSING_LUT_REF"

    blank_lut = validate_lut_igst("LUT", "   ")
    assert blank_lut.ok is False
    assert blank_lut.reason == "MISSING_LUT_REF"

    missing_mode = validate_lut_igst(None, "LUT-01")
    assert missing_mode.ok is False
    assert missing_mode.reason == "MISSING_IGST_PAYMENT"

    bad_mode = validate_lut_igst("NONE", None)
    assert bad_mode.ok is False
    assert bad_mode.reason == "INVALID_IGST_PAYMENT"
