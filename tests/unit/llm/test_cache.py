from pydantic import BaseModel

from app.llm import FakeProvider, ProviderChain, ResponseCache


class Doc(BaseModel):
    a: int | None = None


def test_second_identical_call_is_served_from_cache(tmp_path):
    fake = FakeProvider(['{"a": 1}'])
    c = ProviderChain([fake], cache=ResponseCache(tmp_path))
    first = c.extract(Doc, "same text")
    second = c.extract(Doc, "same text")
    assert first.data == second.data == Doc(a=1)
    assert not first.cached and second.cached
    assert len(fake.calls) == 1


def test_different_text_or_images_miss_the_cache(tmp_path):
    fake = FakeProvider(['{"a": 1}', '{"a": 2}', '{"a": 3}'])
    c = ProviderChain([fake], cache=ResponseCache(tmp_path))
    assert c.extract(Doc, "one").data.a == 1
    assert c.extract(Doc, "two").data.a == 2
    assert c.extract(Doc, "two", [b"img"]).data.a == 3


def test_failures_are_not_cached(tmp_path):
    c = ProviderChain([FakeProvider(["bad", "bad"])], cache=ResponseCache(tmp_path))
    try:
        c.extract(Doc, "t")
    except Exception:
        pass
    assert list(tmp_path.glob("*.json")) == []


def test_cache_is_keyed_by_provider_and_model(tmp_path):
    cache = ResponseCache(tmp_path)
    cache.set("p", "m1", "h", {"a": 1})
    assert cache.get("p", "m1", "h") == {"a": 1}
    assert cache.get("p", "m2", "h") is None and cache.get("q", "m1", "h") is None
