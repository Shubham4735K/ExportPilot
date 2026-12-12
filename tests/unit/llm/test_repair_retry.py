import pytest
from pydantic import BaseModel

from app.llm import FakeProvider, LLMValidationError, ProviderChain
from app.llm.client import parse_json


class Doc(BaseModel):
    qty: int


def test_parse_tolerates_fences_and_prose():
    assert parse_json('```json\n{"qty": 1}\n```') == {"qty": 1}
    assert parse_json('Sure! {"qty": 1} done') == {"qty": 1}


def test_invalid_json_then_valid_repairs_once():
    fake = FakeProvider(["not json", '{"qty": 5}'])
    r = ProviderChain([fake]).extract(Doc, "t")
    assert r.data.qty == 5 and r.repaired
    assert len(fake.calls) == 2 and "not valid" in fake.calls[1]["prompt"]


def test_schema_mismatch_then_valid_repairs_once():
    r = ProviderChain([FakeProvider(['{"qty": "abc"}', '{"qty": 2}'])]).extract(Doc, "t")
    assert r.data.qty == 2 and r.repaired


def test_invalid_twice_raises_after_exactly_one_retry():
    fake = FakeProvider(["bad", '{"nope": 1}'])
    with pytest.raises(LLMValidationError):
        ProviderChain([fake]).extract(Doc, "t")
    assert len(fake.calls) == 2


def test_validation_failure_does_not_fail_over():
    second = FakeProvider(['{"qty": 1}'])
    with pytest.raises(LLMValidationError):
        ProviderChain([FakeProvider(["bad", "bad"]), second]).extract(Doc, "t")
    assert second.calls == []
