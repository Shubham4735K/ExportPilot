"""Gemini over REST (httpx). Vision-capable. Reads its key from the environment only."""

from __future__ import annotations

import base64

import httpx

from .base import ProviderError


class GeminiProvider:
    name = "gemini"
    supports_images = True

    def __init__(self, api_key: str, model: str, *, timeout: float = 60.0, client: httpx.Client | None = None):
        self.api_key = api_key
        self.model = model
        self.client = client or httpx.Client(timeout=timeout)

    def generate(self, *, system: str, prompt: str, images: list[bytes] | None = None, json_mode: bool = True) -> str:
        parts: list[dict] = [{"text": prompt}]
        for img in images or []:
            parts.append({"inline_data": {"mime_type": "image/png", "data": base64.b64encode(img).decode("ascii")}})
        body: dict = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"temperature": 0},
        }
        if json_mode:
            body["generationConfig"]["responseMimeType"] = "application/json"
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        try:
            resp = self.client.post(url, json=body, headers={"x-goog-api-key": self.api_key})
        except httpx.HTTPError as e:
            raise ProviderError(f"gemini: {type(e).__name__}", provider=self.name) from e
        if resp.status_code != 200:
            raise ProviderError(f"gemini: HTTP {resp.status_code}", provider=self.name, status=resp.status_code)
        try:
            return "".join(p.get("text", "") for p in resp.json()["candidates"][0]["content"]["parts"])
        except (KeyError, IndexError, TypeError, ValueError) as e:
            raise ProviderError("gemini: empty or malformed reply", provider=self.name) from e
