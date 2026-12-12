"""Types shared by every layer: money, schemes, provenance, citations."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field


def _no_float(value: Any) -> Any:
    """CLAUDE.md rule 3: money, rates, caps and quantities are Decimal, built from strings, never float."""
    if isinstance(value, float):
        raise ValueError("floats are not allowed for money/rates/quantities; pass a string such as '2.5'")
    return value


Dec = Annotated[Decimal, BeforeValidator(_no_float)]

DocType = Literal["invoice", "packing_list", "shipping_bill", "purchase_order"]
DOC_TYPES: tuple[DocType, ...] = ("invoice", "packing_list", "shipping_bill", "purchase_order")
Scheme = Literal["RoDTEP", "RoSCTL", "Drawback"]
SCHEMES: tuple[Scheme, ...] = ("RoSCTL", "RoDTEP", "Drawback")
Authorisation = Literal["AA", "EPCG", "EOU", "SEZ", "DFIA"]
Severity = Literal["blocker", "warning", "info"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Provenance(StrictModel):
    """CLAUDE.md rule 4: all six fields are required for every rule and rate row."""

    source: str = Field(min_length=1, description="Corpus file (path under data/corpus) or project document")
    page: int = Field(ge=1)
    effective_from: date
    effective_to: date | None = Field(description="None = open-ended")
    verified_by: str = Field(min_length=1)
    verified_on: date
    notification_ref: str | None = None


class Citation(StrictModel):
    key: str
    source: str
    page: int
    quote: str
    chunk_id: int | None = None
