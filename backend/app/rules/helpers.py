"""Small helpers shared by rule modules."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from app.models import DOC_TYPES, DocType, FieldRef, Shipment, ValidationFinding

from .registry import get

DOC_LABEL: dict[str, str] = {
    "invoice": "Invoice",
    "packing_list": "Packing list",
    "shipping_bill": "Shipping bill",
    "purchase_order": "Purchase order",
    "manual": "Manual entry",
}


def doc_values(s: Shipment, path: str, docs: Iterable[DocType] = DOC_TYPES) -> list[tuple[DocType, str]]:
    """(doc, raw value) for each document that carries a non-empty value at `path`."""
    out = []
    for doc in docs:
        f = s.per_document.get(doc, {}).get(path)
        if f is not None and f.value not in (None, ""):
            out.append((doc, f.value))
    return out


def disagreements(
    values: list[tuple[DocType, str]], norm: Callable[[str], Any]
) -> list[tuple[DocType, str, Any]] | None:
    """Return the normalised values if they are not all equal, else None."""
    normalised = [(d, v, norm(v)) for d, v in values]
    if len({n for _, _, n in normalised}) > 1:
        return normalised
    return None


def evidence(normalised: list[tuple[DocType, str, Any]], path: str) -> list[FieldRef]:
    return [FieldRef(doc_type=d, field_path=path, value=v) for d, v, _ in normalised]


def make_finding(
    rule_id: str,
    detail: str,
    *,
    line_no: int | None = None,
    refs: list[FieldRef] | None = None,
    fix: str | None = None,
) -> ValidationFinding:
    reg = get(rule_id)
    m = reg.meta
    return ValidationFinding(
        rule_id=m.id,
        rule_version=m.version,
        area=m.area if m.area != "amount" else "eligibility",
        severity=m.severity,
        title=m.title,
        detail=detail,
        line_no=line_no,
        evidence=refs or [],
        suggested_fix=fix,
        citations=list(reg.citations),
    )


def describe(normalised: list[tuple[DocType, str, Any]]) -> str:
    return " ≠ ".join(f"{DOC_LABEL[d]} {v}" for d, v, _ in normalised)
