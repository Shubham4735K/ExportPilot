"""Deterministic parsers, validators and normalisers. Pure functions; the one place tolerances would live.

Minimal set needed by the mismatch/compliance rules. Harsh (PLAN H3) extends this module; keep the signatures.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

_GSTIN_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_GSTIN_RE = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
_IEC_RE = re.compile(r"^[A-Z0-9]{10}$")

# Shipping-document unit spellings -> schedule UQC (as printed in Appendix 4R / AIR schedules).
UQC_ALIASES: dict[str, str] = {
    "PCS": "Piece", "PC": "Piece", "PIECE": "Piece", "PIECES": "Piece",
    "NOS": "u", "NO": "u", "U": "u", "UNIT": "u", "UNITS": "u",
    "KGS": "Kg", "KG": "Kg", "KILOGRAM": "Kg", "KILOGRAMS": "Kg",
    "MTR": "m", "MTRS": "m", "M": "m", "METRE": "m", "METER": "m",
    "SQM": "m2", "M2": "m2", "SQ M": "m2",
}  # fmt: skip

_LEGAL_SUFFIXES = (
    "private limited", "pvt ltd", "pvt", "limited", "ltd", "llp", "llc", "inc", "gmbh", "ag", "ab", "bv",
    "jsc", "co", "company", "corp", "corporation", "plc", "sa", "srl", "spa", "fze", "fzco",
)  # fmt: skip


def gstin_check_char(first14: str) -> str:
    total = 0
    for i, ch in enumerate(first14):
        q, r = divmod(_GSTIN_CHARS.index(ch) * (2 if i % 2 else 1), 36)
        total += q + r
    return _GSTIN_CHARS[(36 - total % 36) % 36]


def gstin_problems(gstin: str | None, iec: str | None = None) -> list[str]:
    """Empty list = valid. Checks format, check character, and PAN segment vs a PAN-based IEC."""
    if not gstin:
        return ["GSTIN missing"]
    g = gstin.strip().upper()
    if len(g) != 15:
        return [f"GSTIN must be 15 characters (got {len(g)})"]
    if not _GSTIN_RE.match(g):
        return ["GSTIN format invalid (expected 2-digit state + PAN + entity + 'Z' + check)"]
    problems = []
    # State-code list check deliberately omitted: no state-code table in the corpus (CLAUDE.md rule 2).
    if gstin_check_char(g[:14]) != g[14]:
        problems.append("GSTIN check character is wrong")
    if iec and len(iec) == 10 and re.match(r"^[A-Z]{5}\d{4}[A-Z]$", iec.upper()) and iec.upper() != g[2:12]:
        problems.append("PAN in GSTIN does not match IEC")
    return problems


def iec_problems(iec: str | None) -> list[str]:
    if not iec:
        return ["IEC missing"]
    if not _IEC_RE.match(iec.strip().upper()):
        return ["IEC must be 10 alphanumeric characters"]
    return []


def normalise_hs(hs: str | None) -> str | None:
    """Strip dots/spaces. Returns the digits, or None if empty."""
    if hs is None:
        return None
    digits = re.sub(r"[\s.]", "", hs)
    return digits or None


def is_hs8(hs: str | None) -> bool:
    return bool(hs) and len(hs) == 8 and hs.isdigit()


def normalise_uqc(uqc: str | None) -> str | None:
    if uqc is None:
        return None
    return UQC_ALIASES.get(uqc.strip().upper(), uqc.strip())


def parse_decimal(value: object) -> Decimal | None:
    """Exact-match comparisons use 2 dp after normalisation (SPEC §2.4)."""
    if value is None or value == "":
        return None
    if isinstance(value, float):
        raise TypeError("float not allowed")
    try:
        return Decimal(str(value).replace(",", "").strip())
    except InvalidOperation:
        return None


def normalise_amount(value: object, places: int = 2) -> Decimal | None:
    d = parse_decimal(value)
    return None if d is None else d.quantize(Decimal(1).scaleb(-places))


def normalise_party_name(name: str | None) -> str | None:
    """Case, punctuation, whitespace and trailing legal suffixes (GmbH/Ltd/LLC/...) are ignored."""
    if not name:
        return None
    n = re.sub(r"[^\w\s]", " ", name.lower())
    n = re.sub(r"\s+", " ", n).strip()
    changed = True
    while changed:
        changed = False
        for suffix in _LEGAL_SUFFIXES:
            if n.endswith(" " + suffix):
                n = n[: -len(suffix) - 1].strip()
                changed = True
    return n


def normalise_code(value: str | None) -> str | None:
    """Upper-case, no whitespace: incoterms, country codes, IEC."""
    return None if value is None else re.sub(r"\s", "", value).upper() or None


# --- Structured format validators (PLAN H3) ---

_PAN_RE = re.compile(r"^[A-Z]{5}\d{4}[A-Z]$")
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
        code_point = _GSTIN_CHARS.find(ch)
        if code_point < 0:
            raise ValueError(f"Invalid base-36 character {ch!r} in GSTIN prefix.")
        # Official GSTN Luhn-mod-36 weights alternate 1, 2 starting from index 0.
        weight = 1 if idx % 2 == 0 else 2
        product = code_point * weight
        total += (product // 36) + (product % 36)

    check_code = (36 - (total % 36)) % 36
    return _GSTIN_CHARS[check_code]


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
