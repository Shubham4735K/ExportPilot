import pytest
from pydantic import BaseModel

from app.config import Settings
from app.llm import FakeProvider, ProviderChain, ProviderError, build_client


class Doc(BaseModel):
    invoice_no: str | None = None
    port: str | None = None


def test_fake_default_reply_is_empty_object():
    r = ProviderChain([FakeProvider()]).extract(Doc, "text")
    assert r.data == Doc() and r.provider == "fake" and not r.cached


def test_fake_list_dict_callable_and_errors():
    assert FakeProvider(["a", "b"]).generate(system="", prompt="x") == "a"
    assert FakeProvider({"needle": "hit"}).generate(system="", prompt="has needle") == "hit"
    assert FakeProvider(lambda s, p: p.upper()).generate(system="", prompt="x") == "X"
    with pytest.raises(ProviderError):
        FakeProvider({"needle": "hit"}).generate(system="", prompt="nothing")
    with pytest.raises(ProviderError):
        FakeProvider([]).generate(system="", prompt="x")


def test_extract_requires_input():
    with pytest.raises(ValueError):
        ProviderChain([FakeProvider()]).extract(Doc, None)


def test_extract_valid_reply_and_prompt_contents():
    fake = FakeProvider(['{"invoice_no": "INV-9", "port": null}'])
    r = ProviderChain([fake]).extract(Doc, "Invoice No: INV-9", instructions="Invoice.")
    assert r.data.invoice_no == "INV-9"
    assert "Invoice No: INV-9" in fake.calls[0]["prompt"] and "invoice_no" in fake.calls[0]["prompt"]


def test_build_client_fake_is_default_and_missing_key_fails(monkeypatch):
    s = lambda p: Settings(data_dir=None, llm_provider=p, database_url=None)  # noqa: E731
    assert build_client(s("fake")).providers[0].name == "fake"
    with pytest.raises(Exception, match="API key"):
        build_client(s("gemini"), env={})


def test_build_client_primary_then_fallback():
    s = Settings(data_dir=None, llm_provider="groq", database_url=None)
    c = build_client(s, env={"GROQ_API_KEY": "k", "GEMINI_API_KEY": "k"})
    assert [p.name for p in c.providers] == ["groq", "gemini"]
