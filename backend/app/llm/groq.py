"""Groq (OpenAI-compatible chat API) over httpx. Text only."""

from __future__ import annotations

import httpx

from .base import ProviderError


class GroqProvider:
    name = "groq"
    supports_images = False

    def __init__(self, api_key: str, model: str, *, timeout: float = 60.0, client: httpx.Client | None = None):
        self.api_key = api_key
        self.model = model
        self.client = client or httpx.Client(timeout=timeout)

    def generate(self, *, system: str, prompt: str, images: list[bytes] | None = None, json_mode: bool = True) -> str:
        if images:
            raise ProviderError("groq: text-only, cannot take images", provider=self.name)
        body: dict = {
            "model": self.model,
            "temperature": 0,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
        }
        if json_mode:
            # OpenAI-style JSON mode; free-text explanations (json_mode=False) must not force a JSON object.
            body["response_format"] = {"type": "json_object"}
        try:
            resp = self.client.post(
                "https://api.groq.com/openai/v1/chat/completions",
                json=body,
                headers={"Authorization": f"Bearer {self.api_key}"},
            )
        except httpx.HTTPError as e:
            raise ProviderError(f"groq: {type(e).__name__}", provider=self.name) from e
        if resp.status_code != 200:
            raise ProviderError(f"groq: HTTP {resp.status_code}", provider=self.name, status=resp.status_code)
        try:
            return resp.json()["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError, ValueError) as e:
            raise ProviderError("groq: empty or malformed reply", provider=self.name) from e
