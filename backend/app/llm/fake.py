"""Deterministic provider for tests and offline demos. Never touches the network."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .base import ProviderError

Responder = Callable[[str, str], str]


class FakeProvider:
    """`responses` may be: a list (consumed in order; Exception items are raised), a dict
    (substring of the prompt -> reply), a callable (system, prompt) -> reply, or None ("{}")."""

    name = "fake"
    supports_images = True

    def __init__(self, responses: list[Any] | dict[str, str] | Responder | None = None, model: str = "fake-1"):
        self.model = model
        self.responses = responses
        self.calls: list[dict[str, Any]] = []

    def generate(self, *, system: str, prompt: str, images: list[bytes] | None = None, json_mode: bool = True) -> str:
        self.calls.append({"system": system, "prompt": prompt, "images": images, "json_mode": json_mode})
        r = self.responses
        if r is None:
            return "{}"
        if callable(r):
            return r(system, prompt)
        if isinstance(r, dict):
            for needle, reply in r.items():
                if needle in prompt:
                    return reply
            raise ProviderError("fake: no scripted reply matches the prompt", provider=self.name)
        if not r:
            raise ProviderError("fake: scripted replies exhausted", provider=self.name)
        item = r.pop(0)
        if isinstance(item, Exception):
            raise item
        return item
