import json

import httpx
import pytest
from pydantic import BaseModel

from app.llm import GeminiProvider, GroqProvider, ProviderChain, ProviderError


class Doc(BaseModel):
    a: int | None = None


def _client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_gemini_request_and_parse():
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["key"] = req.headers["x-goog-api-key"]
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": '{"a": 3}'}]}}]})

    p = GeminiProvider("k", "m", client=_client(handler))
    assert ProviderChain([p]).extract(Doc, "t", [b"x"]).data.a == 3
    assert seen["key"] == "k"
    assert seen["body"]["generationConfig"]["temperature"] == 0
    assert any("inline_data" in part for part in seen["body"]["contents"][0]["parts"])


def test_groq_request_and_parse():
    def handler(req: httpx.Request) -> httpx.Response:
        assert req.headers["authorization"] == "Bearer k"
        body = json.loads(req.content)
        assert body["temperature"] == 0 and body["response_format"] == {"type": "json_object"}
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"a": 4}'}}]})

    assert ProviderChain([GroqProvider("k", "m", client=_client(handler))]).extract(Doc, "t").data.a == 4


@pytest.mark.parametrize("cls", [GeminiProvider, GroqProvider])
@pytest.mark.parametrize("status", [429, 500, 503])
def test_http_errors_become_provider_errors(cls, status):
    p = cls("k", "m", client=_client(lambda r: httpx.Response(status)))
    with pytest.raises(ProviderError) as e:
        p.generate(system="s", prompt="p")
    assert e.value.status == status


def test_network_error_becomes_provider_error():
    def boom(req):
        raise httpx.ConnectError("down")

    with pytest.raises(ProviderError):
        GroqProvider("k", "m", client=_client(boom)).generate(system="s", prompt="p")


def test_groq_rejects_images():
    with pytest.raises(ProviderError):
        GroqProvider("k", "m", client=_client(lambda r: httpx.Response(200))).generate(
            system="s", prompt="p", images=[b"x"]
        )


def test_json_mode_off_sends_no_json_constraint():
    """Explanations are prose with [c:id] citations: json_mode=False must not force a JSON reply."""
    bodies = []

    def handler(req: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(req.content))
        if "generationConfig" in bodies[-1]:
            return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "prose"}]}}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": "prose"}}]})

    assert (
        GeminiProvider("k", "m", client=_client(handler)).generate(system="s", prompt="p", json_mode=False) == "prose"
    )
    assert GroqProvider("k", "m", client=_client(handler)).generate(system="s", prompt="p", json_mode=False) == "prose"
    assert "responseMimeType" not in bodies[0]["generationConfig"]
    assert "response_format" not in bodies[1]
