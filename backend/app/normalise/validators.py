"""Deterministic format and compliance validators for ExportPilot."""

from __future__ import annotations

import re
from dataclasses import dataclass

_GSTIN_CHARSET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_GSTIN_RE = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
_PAN_RE = re.compile(r"^[A-Z]{5}\d{4}[A-Z]$")
_IEC_RE = re.compile(r"^[A-Z0-9]{10}$")
_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
_HS_STRIP_RE = re.compile(r"[.\s-]+")
_HS_VALID_RE = re.compile(r"^\d{8}$")

INCOTERMS_2020: frozenset[str] = frozenset(
    {"EXW", "FCA", "CPT", "CIP", "DAP", "DPU", "DDP", "FAS", "FOB", "CFR", "CIF"}
)
_IGST_PAYMENT_MODES: frozenset[str] = frozenset({"LUT", "IGST_PAID"})


@dataclass(frozen=True)
class ValidationResult:
    """Result of a deterministic field or compliance validation."""

    ok: bool
    reason: str = ""
    message: str = ""

    def __bool__(self) -> bool:
        return self.ok


def gstin_checksum_char(gstin: str) -> str:
    """Compute the 15th base-36 checksum character for a 14-char GSTIN prefix (or 15-char GSTIN)."""
    cleaned = gstin.strip().upper()
    if len(cleaned) not in (14, 15):
        raise ValueError(
            f"Expected 14 or 15 characters for GSTIN checksum, got {len(cleaned)}."
        )

    prefix = cleaned[:14]
    total = 0
    for idx, ch in enumerate(prefix):
        code_point = _GSTIN_CHARSET.find(ch)
        if code_point < 0:
            raise ValueError(f"Invalid base-36 character {ch!r} in GSTIN prefix.")
        # Official GSTN Luhn-mod-36 weights alternate 1, 2 starting from index 0.
        weight = 1 if idx % 2 == 0 else 2
        product = code_point * weight
        total += (product // 36) + (product % 36)

    check_code = (36 - (total % 36)) % 36
    return _GSTIN_CHARSET[check_code]


def gstin_state_code(gstin: str | None) -> str | None:
    """Extract the 2-digit state code from a structurally valid GSTIN, else None."""
    if not gstin:
        return None
    cleaned = gstin.strip().upper()
    if not _GSTIN_RE.fullmatch(cleaned):
        return None
    return cleaned[:2]


def gstin_pan(gstin: str | None) -> str | None:
    """Extract the 10-character PAN segment from a structurally valid GSTIN, else None."""
    if not gstin:
        return None
    cleaned = gstin.strip().upper()
    if not _GSTIN_RE.fullmatch(cleaned):
        return None
    return cleaned[2:12]


def pan_consistent_with_iec(gstin: str | None, iec: str | None) -> bool | None:
    """Return True/False if GSTIN PAN matches a PAN-format IEC, or None when it cannot be judged."""
    pan = gstin_pan(gstin)
    if pan is None or not iec:
        return None
    iec_clean = iec.strip().upper()
    # Legacy pre-GST IECs are 10 digits rather than a PAN; only PAN-shaped IECs can be compared.
    if not _PAN_RE.fullmatch(iec_clean):
        return None
    return pan == iec_clean


def validate_iec(iec: str | None) -> ValidationResult:
    """Validate an Importer-Exporter Code (10 ASCII alphanumeric characters)."""
    if iec is None or not iec.strip():
        return ValidationResult(ok=False, reason="MISSING", message="IEC is missing.")

    cleaned = iec.strip().upper()
    if len(cleaned) != 10:
        return ValidationResult(
            ok=False,
            reason="INVALID_LENGTH",
            message=f"IEC must be 10 characters, got {len(cleaned)}.",
        )
    if not _IEC_RE.fullmatch(cleaned):
        return ValidationResult(
            ok=False,
            reason="INVALID_FORMAT",
            message="IEC must contain only ASCII alphanumeric characters.",
        )
    return ValidationResult(ok=True)


def validate_gstin(gstin: str | None) -> ValidationResult:
    """Validate a 15-character Indian GSTIN (structure, non-00 state code, and base-36 checksum)."""
    if gstin is None or not gstin.strip():
        return ValidationResult(ok=False, reason="MISSING", message="GSTIN is missing.")

    cleaned = gstin.strip().upper()
    if len(cleaned) != 15:
        return ValidationResult(
            ok=False,
            reason="INVALID_LENGTH",
            message=f"GSTIN must be 15 characters, got {len(cleaned)}.",
        )
    if not _GSTIN_RE.fullmatch(cleaned):
        return ValidationResult(
            ok=False,
            reason="INVALID_FORMAT",
            message="GSTIN does not match the 15-character GSTIN structure.",
        )
    if cleaned[:2] == "00":
        return ValidationResult(
            ok=False,
            reason="INVALID_STATE_CODE",
            message="GSTIN state code '00' is invalid.",
        )
    expected_check = gstin_checksum_char(cleaned[:14])
    if cleaned[14] != expected_check:
        return ValidationResult(
            ok=False,
            reason="INVALID_CHECKSUM",
            message=f"GSTIN checksum '{cleaned[14]}' is invalid (expected '{expected_check}').",
        )
    return ValidationResult(ok=True)


def validate_hs_code(hs_code: str | None) -> ValidationResult:
    """Validate an 8-digit ITC-HS code after stripping dots, spaces, and hyphens."""
    if hs_code is None:
        return ValidationResult(
            ok=False, reason="MISSING", message="HS code is missing."
        )

    cleaned = _HS_STRIP_RE.sub("", hs_code)
    if not cleaned:
        return ValidationResult(
            ok=False, reason="MISSING", message="HS code is missing."
        )
    if not cleaned.isascii() or not cleaned.isdigit():
        return ValidationResult(
            ok=False,
            reason="INVALID_FORMAT",
            message="HS code must contain only digits (with optional dots, spaces, or hyphens).",
        )
    if not _HS_VALID_RE.fullmatch(cleaned):
        return ValidationResult(
            ok=False,
            reason="INVALID_LENGTH",
            message=f"HS code must be 8 digits after stripping separators, got {len(cleaned)}.",
        )
    return ValidationResult(ok=True)


def validate_ad_code(ad_code: str | None) -> ValidationResult:
    """Validate Authorised Dealer (AD) code presence."""
    if ad_code is None or not ad_code.strip():
        return ValidationResult(
            ok=False, reason="MISSING", message="AD code is missing."
        )
    return ValidationResult(ok=True)


def validate_currency(currency: str | None) -> ValidationResult:
    """Validate a 3-letter ISO-style currency code."""
    if currency is None or not currency.strip():
        return ValidationResult(
            ok=False, reason="MISSING", message="Currency code is missing."
        )

    cleaned = currency.strip().upper()
    if len(cleaned) != 3:
        return ValidationResult(
            ok=False,
            reason="INVALID_LENGTH",
            message=f"Currency code must be 3 letters, got {len(cleaned)}.",
        )
    if not _CURRENCY_RE.fullmatch(cleaned):
        return ValidationResult(
            ok=False,
            reason="INVALID_FORMAT",
            message="Currency code must contain 3 ASCII letters.",
        )
    return ValidationResult(ok=True)


def validate_incoterm(incoterm: str | None) -> ValidationResult:
    """Validate against the 11 official Incoterms 2020 codes."""
    if incoterm is None or not incoterm.strip():
        return ValidationResult(
            ok=False, reason="MISSING", message="Incoterm is missing."
        )

    cleaned = incoterm.strip().upper()
    if cleaned not in INCOTERMS_2020:
        return ValidationResult(
            ok=False,
            reason="INVALID_INCOTERM",
            message=f"Incoterm '{cleaned}' is not in Incoterms 2020.",
        )
    return ValidationResult(ok=True)


def validate_lut_igst(
    igst_payment: str | None, lut_ref: str | None = None
) -> ValidationResult:
    """Validate IGST payment mode (LUT or IGST_PAID) and LUT reference presence when LUT is used."""
    if igst_payment is None or not igst_payment.strip():
        return ValidationResult(
            ok=False,
            reason="MISSING_IGST_PAYMENT",
            message="IGST payment mode (LUT or IGST_PAID) is missing.",
        )

    mode = re.sub(r"\s+", "_", igst_payment.strip().upper())
    if mode not in _IGST_PAYMENT_MODES:
        return ValidationResult(
            ok=False,
            reason="INVALID_IGST_PAYMENT",
            message=f"Invalid IGST payment mode '{igst_payment.strip()}'; expected 'LUT' or 'IGST_PAID'.",
        )
    if mode == "LUT" and (lut_ref is None or not lut_ref.strip()):
        return ValidationResult(
            ok=False,
            reason="MISSING_LUT_REF",
            message="LUT reference is required when exporting under LUT.",
        )
    return ValidationResult(ok=True)
