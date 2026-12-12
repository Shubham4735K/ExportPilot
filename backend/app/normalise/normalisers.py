"""Deterministic parsers and normalisers for ExportPilot."""

from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from app.normalise.validators import INCOTERMS_2020

HSMatchLevel = Literal["exact", "six_digit_only", "different", "unknown"]

_HS_STRIP_RE = re.compile(r"[.\s-]+")
_HS_VALID_RE = re.compile(r"^\d{8}$")
_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")

_CURRENCY_PREFIX_RE = re.compile(
    r"^(?:RS\.?|INR|USD|EUR|GBP|AED|JPY|CHF|CAD|AUD|SGD|CNY|HKD)(?=\s|[0-9+\-.(]|$)",
    re.IGNORECASE,
)
_CURRENCY_SUFFIX_RE = re.compile(
    r"(?:\s+(?:RS\.?|INR|USD|EUR|GBP|AED|JPY|CHF|CAD|AUD|SGD|CNY|HKD)|/-)$",
    re.IGNORECASE,
)
_GROUPED_INT_RE = re.compile(r"^(?:\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})*,\d{3})$")
_PLAIN_DECIMAL_RE = re.compile(r"^(?:\d+(?:\.\d+)?|\.\d+)$")

_MONEY_QUANT = Decimal("0.01")
_WEIGHT_QUANT = Decimal("0.001")

_TEXT_TRANS = str.maketrans(
    {
        "\u2010": "-",
        "\u2011": "-",
        "\u2012": "-",
        "\u2013": "-",
        "\u2014": "-",
        "\u2015": "-",
        "\u2212": "-",
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
    }
)
_PARTY_EXTRA_TRANS = str.maketrans({"ø": "o", "ł": "l", "đ": "d", "æ": "ae", "œ": "oe"})

# Canonical ICEGATE UQC aliases only; never perform unit conversions (e.g. GMS -> KGS).
_UQC_ALIASES: dict[str, str] = {
    "NO": "NOS",
    "NOS": "NOS",
    "NUMBER": "NOS",
    "NUMBERS": "NOS",
    "PC": "NOS",
    "PCS": "NOS",
    "PIECE": "NOS",
    "PIECES": "NOS",
    "UNIT": "NOS",
    "UNITS": "NOS",
    "EA": "NOS",
    "EACH": "NOS",
    "U": "NOS",
    "KG": "KGS",
    "KGS": "KGS",
    "KILO": "KGS",
    "KILOS": "KGS",
    "KILOGRAM": "KGS",
    "KILOGRAMS": "KGS",
    "KILOGRAMME": "KGS",
    "KILOGRAMMES": "KGS",
    "G": "GMS",
    "GM": "GMS",
    "GMS": "GMS",
    "GRAM": "GMS",
    "GRAMS": "GMS",
    "GRAMME": "GMS",
    "GRAMMES": "GMS",
    "MT": "MTS",
    "MTS": "MTS",
    "TON": "MTS",
    "TONS": "MTS",
    "TONNE": "MTS",
    "TONNES": "MTS",
    "METRIC TON": "MTS",
    "METRIC TONS": "MTS",
    "METRIC TONNE": "MTS",
    "METRIC TONNES": "MTS",
    "M": "MTR",
    "MTR": "MTR",
    "MTRS": "MTR",
    "METER": "MTR",
    "METERS": "MTR",
    "METRE": "MTR",
    "METRES": "MTR",
    "SQM": "SQM",
    "SQ M": "SQM",
    "SQ MTR": "SQM",
    "M2": "SQM",
    "SQUARE METER": "SQM",
    "SQUARE METERS": "SQM",
    "SQUARE METRE": "SQM",
    "SQUARE METRES": "SQM",
    "CBM": "CBM",
    "M3": "CBM",
    "CU M": "CBM",
    "CUBIC METER": "CBM",
    "CUBIC METERS": "CBM",
    "CUBIC METRE": "CBM",
    "CUBIC METRES": "CBM",
    "L": "LTR",
    "LT": "LTR",
    "LTR": "LTR",
    "LTRS": "LTR",
    "LITER": "LTR",
    "LITERS": "LTR",
    "LITRE": "LTR",
    "LITRES": "LTR",
    "SET": "SET",
    "SETS": "SET",
    "PR": "PRS",
    "PRS": "PRS",
    "PAIR": "PRS",
    "PAIRS": "PRS",
    "DOZ": "DOZ",
    "DOZEN": "DOZ",
    "DOZENS": "DOZ",
    "DZN": "DOZ",
    "BOX": "BOX",
    "BOXES": "BOX",
    "BX": "BOX",
    "CTN": "CTN",
    "CTNS": "CTN",
    "CARTON": "CTN",
    "CARTONS": "CTN",
    "PKT": "PKT",
    "PKTS": "PKT",
    "PACKET": "PKT",
    "PACKETS": "PKT",
    "PACK": "PKT",
    "PACKS": "PKT",
    "ROL": "ROL",
    "ROLL": "ROL",
    "ROLLS": "ROL",
    "BAG": "BAG",
    "BAGS": "BAG",
    "BTL": "BTL",
    "BTLS": "BTL",
    "BOTTLE": "BTL",
    "BOTTLES": "BTL",
    "SQF": "SQF",
    "SQFT": "SQF",
    "SQ FT": "SQF",
}

_SINGLE_LEGAL_SUFFIXES: frozenset[str] = frozenset(
    {
        "ltd",
        "limited",
        "pvt",
        "private",
        "llc",
        "llp",
        "lp",
        "inc",
        "incorporated",
        "corp",
        "corporation",
        "co",
        "company",
        "gmbh",
        "ag",
        "kg",
        "ohg",
        "ug",
        "mbh",
        "sa",
        "sas",
        "sarl",
        "srl",
        "spa",
        "bv",
        "nv",
        "ab",
        "as",
        "aps",
        "oy",
        "oyj",
        "plc",
        "pty",
        "bhd",
        "sdn",
        "kk",
        "fzco",
        "fze",
        "pjsc",
        "jsc",
        "ooo",
        "ulc",
        "pc",
        "pllc",
        "ltee",
    }
)
_MULTI_LEGAL_SUFFIXES: tuple[tuple[str, ...], ...] = (
    ("g", "m", "b", "h"),
    ("s", "a", "r", "l"),
    ("p", "j", "s", "c"),
    ("f", "z", "c", "o"),
    ("p", "l", "l", "c"),
    ("l", "l", "c"),
    ("l", "l", "p"),
    ("p", "v", "t"),
    ("l", "t", "d"),
    ("p", "l", "c"),
    ("p", "t", "y"),
    ("s", "r", "l"),
    ("s", "p", "a"),
    ("s", "a", "s"),
    ("i", "n", "c"),
    ("b", "v"),
    ("n", "v"),
    ("s", "a"),
    ("a", "g"),
    ("k", "g"),
    ("c", "o"),
)

_ISO_DATE_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?$"
)
_ISO_SLASH_DATE_RE = re.compile(r"^\d{4}/\d{1,2}/\d{1,2}$")
_ORDINAL_DAY_RE = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)\b", re.IGNORECASE)
_SEPT_RE = re.compile(r"\bsept\b", re.IGNORECASE)
_DATE_FORMATS: tuple[str, ...] = (
    "%d/%m/%Y",
    "%d-%m-%Y",
    "%d.%m.%Y",
    "%d/%m/%y",
    "%d-%m-%y",
    "%d.%m.%y",
    "%d %b %Y",
    "%d-%b-%Y",
    "%d/%b/%Y",
    "%d.%b.%Y",
    "%d %B %Y",
    "%d-%B-%Y",
    "%d/%B/%Y",
    "%d.%B.%Y",
    "%b %d %Y",
    "%B %d %Y",
    "%d %b %y",
    "%d-%b-%y",
    "%d %B %y",
    "%d-%B-%y",
    "%b %d %y",
    "%B %d %y",
    "%Y %b %d",
    "%Y-%b-%d",
    "%Y %B %d",
    "%Y-%B-%d",
)


def _strip_currency_affixes(text: str) -> str:
    """Strip Unicode currency symbols and common currency prefixes/suffixes."""
    s = text.strip()
    while True:
        prev = s
        while s and unicodedata.category(s[0]) == "Sc":
            s = s[1:].strip()
        while s and unicodedata.category(s[-1]) == "Sc":
            s = s[:-1].strip()
        s = _CURRENCY_PREFIX_RE.sub("", s).strip()
        s = _CURRENCY_SUFFIX_RE.sub("", s).strip()
        if s == prev:
            break
    return s


def parse_decimal(value: str | int | Decimal) -> Decimal:
    """Parse a string, int, or Decimal into Decimal.

    Rejects float and bool with TypeError. Supports Indian and Western comma
    grouping, currency symbols/prefixes, and parentheses as negative values.
    """
    if isinstance(value, bool):
        raise TypeError("bool is not allowed; pass str, int, or Decimal.")
    if isinstance(value, float):
        raise TypeError("float is not allowed; pass str, int, or Decimal.")
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("Non-finite Decimal is not allowed.")
        return value
    if isinstance(value, int):
        return Decimal(value)
    if not isinstance(value, str):
        raise TypeError(f"Expected str, int, or Decimal, got {type(value).__name__}.")

    s = _strip_currency_affixes(value)
    if not s:
        raise ValueError(f"Cannot parse {value!r} as Decimal.")

    negative = False
    if s.startswith("(") and s.endswith(")"):
        negative = True
        s = _strip_currency_affixes(s[1:-1])
        if s.startswith(("+", "-")):
            raise ValueError(f"Cannot combine sign with parentheses in {value!r}.")
    elif s.startswith("-"):
        negative = True
        s = _strip_currency_affixes(s[1:])
    elif s.startswith("+"):
        s = _strip_currency_affixes(s[1:])

    if not s or any(ch.isspace() for ch in s):
        raise ValueError(f"Cannot parse {value!r} as Decimal.")

    if "," in s:
        if s.count(".") > 1:
            raise ValueError(f"Cannot parse {value!r} as Decimal.")
        int_part, dot, frac_part = s.partition(".")
        if "," in frac_part or not _GROUPED_INT_RE.fullmatch(int_part):
            raise ValueError(f"Invalid comma grouping in {value!r}.")
        if dot and not frac_part.isdigit():
            raise ValueError(f"Cannot parse {value!r} as Decimal.")
        s = s.replace(",", "")

    if not _PLAIN_DECIMAL_RE.fullmatch(s):
        raise ValueError(f"Cannot parse {value!r} as Decimal.")

    result = Decimal(s)
    if negative and result != 0:
        result = -result
    return result


def round_money(value: str | int | Decimal) -> Decimal:
    """Round a monetary amount to 2 decimal places using ROUND_HALF_UP."""
    return parse_decimal(value).quantize(_MONEY_QUANT, rounding=ROUND_HALF_UP)


def round_weight(value: str | int | Decimal) -> Decimal:
    """Round a weight value to 3 decimal places using ROUND_HALF_UP."""
    return parse_decimal(value).quantize(_WEIGHT_QUANT, rounding=ROUND_HALF_UP)


def normalise_hs(hs_code: str | None) -> str | None:
    """Normalise an 8-digit HS code by stripping dots, spaces, and hyphens."""
    if hs_code is None:
        return None
    cleaned = _HS_STRIP_RE.sub("", hs_code)
    if not _HS_VALID_RE.fullmatch(cleaned):
        return None
    return cleaned


def hs_chapter(hs_code: str | None) -> str | None:
    """Return the 2-digit HS chapter from a valid 8-digit HS code, else None."""
    norm = normalise_hs(hs_code)
    if norm is None:
        return None
    return norm[:2]


def hs_match_level(a: str | None, b: str | None) -> HSMatchLevel:
    """Compare two HS codes at 8-digit and 6-digit granularity."""
    na = normalise_hs(a)
    nb = normalise_hs(b)
    if na is None or nb is None:
        return "unknown"
    if na == nb:
        return "exact"
    if na[:6] == nb[:6]:
        return "six_digit_only"
    return "different"


def normalise_currency(currency: str | None) -> str | None:
    """Normalise a 3-letter currency code to uppercase, or return None if invalid."""
    if currency is None:
        return None
    cleaned = currency.strip().upper()
    if not _CURRENCY_RE.fullmatch(cleaned):
        return None
    return cleaned


def normalise_incoterm(incoterm: str | None) -> str | None:
    """Normalise an Incoterms 2020 code (stripping named place/dots), or return None if invalid."""
    if incoterm is None or not incoterm.strip():
        return None
    token = incoterm.strip().split()[0].replace(".", "").upper()
    if token in INCOTERMS_2020:
        return token
    return None


def normalise_uqc(uqc: str | None) -> str | None:
    """Map common unit aliases (e.g. PCS/pieces -> NOS, kg -> KGS) without unit conversion."""
    if uqc is None or not uqc.strip():
        return None
    cleaned = re.sub(r"[.\s]+", " ", uqc.strip().upper()).strip()
    if cleaned in _UQC_ALIASES:
        return _UQC_ALIASES[cleaned]
    compact = cleaned.replace(" ", "")
    if compact in _UQC_ALIASES:
        return _UQC_ALIASES[compact]
    return uqc.strip().upper()


def normalise_text(text: str | None) -> str:
    """Normalise free text for span/snippet matching (NFKC, dashes/quotes, casefold, whitespace)."""
    if text is None:
        return ""
    s = unicodedata.normalize("NFKC", text).translate(_TEXT_TRANS).casefold()
    return re.sub(r"\s+", " ", s).strip()


def normalise_party_name(name: str | None) -> str:
    """Normalise a party/consignee name across case, accents, punctuation, and trailing legal suffixes."""
    if name is None or not name.strip():
        return ""
    decomposed = unicodedata.normalize("NFKD", name)
    no_accents = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    folded = no_accents.casefold().translate(_PARTY_EXTRA_TRANS)
    spaced = re.sub(r"[^\w\s]|_", " ", folded)
    tokens = spaced.split()
    if not tokens:
        return ""

    changed = True
    while changed and len(tokens) > 1:
        changed = False
        if tokens[-1] in _SINGLE_LEGAL_SUFFIXES:
            tokens.pop()
            changed = True
            continue
        for suffix in _MULTI_LEGAL_SUFFIXES:
            n = len(suffix)
            if len(tokens) > n and tuple(tokens[-n:]) == suffix:
                del tokens[-n:]
                changed = True
                break

    return " ".join(tokens)


def parse_date(value: str | date | datetime) -> date:
    """Parse day-first (dd/mm/yyyy), ISO (yyyy-mm-dd), and month-name date formats."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        raise TypeError(f"Expected str, date, or datetime, got {type(value).__name__}.")

    s = value.strip()
    if not s:
        raise ValueError("Empty date string.")

    if _ISO_DATE_RE.fullmatch(s):
        return date.fromisoformat(s[:10])
    if _ISO_SLASH_DATE_RE.fullmatch(s):
        return datetime.strptime(s, "%Y/%m/%d").date()

    cleaned = _ORDINAL_DAY_RE.sub(r"\1", s)
    cleaned = _SEPT_RE.sub("Sep", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned.replace(",", " ")).strip()

    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(cleaned, fmt).date()
        except ValueError:
            continue

    raise ValueError(f"Unrecognised date format: {value!r}")
