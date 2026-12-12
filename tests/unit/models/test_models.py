"""Shared models: Decimal money, float rejection, validation."""

from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.models import ExtractedField, LineItem, ShipmentCreate
from app.models.common import Dec  # noqa: F401


def test_money_from_string_is_decimal():
    item = LineItem(line_no=0, fob_inr=ExtractedField[Decimal](value="1250000.50"))
    assert item.fob_inr.value == Decimal("1250000.50")


def test_float_money_is_rejected():
    with pytest.raises(ValidationError, match="float"):
        ShipmentCreate(product_desc="x", hs_code="61091000", destination_country="DE", mode="sea", incoterm="FOB",
                       fob_inr=1250000.5)  # fmt: skip


def test_hs_code_format_validated():
    with pytest.raises(ValidationError):
        ShipmentCreate(product_desc="x", hs_code="6109", destination_country="DE", mode="sea", incoterm="FOB")
    ok = ShipmentCreate(product_desc="x", hs_code="6109.10.00", destination_country="DE", mode="sea", incoterm="FOB")
    assert ok.hs_code == "6109.10.00"


def test_unknown_fields_are_rejected():
    with pytest.raises(ValidationError):
        ShipmentCreate(product_desc="x", hs_code="61091000", destination_country="DE", mode="sea", incoterm="FOB",
                       colour="red")  # fmt: skip


def test_decimal_serialises_as_string_in_json():
    item = LineItem(line_no=0, fob_inr=ExtractedField[Decimal](value="36250.00"))
    assert '"value":"36250.00"' in item.model_dump_json()
