import pytest
from pydantic import BaseModel

from app.llm import AllProvidersFailed, FakeProvider, ProviderChain, ProviderError


class Doc(BaseModel):
    a: int | None = None


def test_falls_over_to_second_provider():
    a = FakeProvider([ProviderError("HTTP 429", status=429)])
    b = FakeProvider(['{"a": 1}'])
    b.name = "second"
    r = ProviderChain([a, b]).extract(Doc, "t")
    assert r.data.a == 1 and r.provider == "second"


def test_all_failing_raises():
    chain = ProviderChain([FakeProvider([ProviderError("x")]), FakeProvider([ProviderError("y")])])
    with pytest.raises(AllProvidersFailed):
        chain.extract(Doc, "t")


def test_text_only_provider_is_skipped_for_images():
    text_only = FakeProvider(['{"a": 9}'])
    text_only.supports_images = False
    vision = FakeProvider(['{"a": 1}'])
    r = ProviderChain([text_only, vision]).extract(Doc, None, [b"img"])
    assert r.data.a == 1 and text_only.calls == []
