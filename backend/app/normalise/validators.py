"""Deterministic parsers, validators and normalisers. Pure functions; the one place tolerances would live.

Minimal set needed by the mismatch/compliance rules. Harsh (PLAN H3) extends this module; keep the signatures.
"""

from __future__ import annotations

import re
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
