"""Failover + cache + validation + one repair retry, on top of raw providers."""

from __future__ import annotations

import json
import re

from pydantic import ValidationError

from .base import AllProvidersFailed, ExtractionResult, LLMValidationError, M, Provider, ProviderError
from .cache import ResponseCache, prompt_hash

EXTRACT_SYSTEM = (
    "You extract fields from an export document. Reply with ONLY one JSON object matching the given JSON "
    "schema: no prose, no code fences. Copy values exactly as written in the document. If a field is not "
    "present, use null. Never guess, infer, calculate or fill in rates, amounts or codes that are not in the text."
)

_FENCE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)


def parse_json(text: str) -> object:
    """Parse a model reply as JSON, tolerating code fences and surrounding prose."""
    t = _FENCE.sub("", text).strip()
    try:
        return json.loads(t)
    except ValueError:
        m = re.search(r"\{.*\}", t, re.DOTALL)
        if not m:
            raise
        return json.loads(m.group(0))


class ProviderChain:
    """Implements LLMClient. `providers[0]` is primary; the rest are fallbacks."""

    def __init__(self, providers: list[Provider], cache: ResponseCache | None = None):
        if not providers:
            raise ValueError("at least one provider is required")
        self.providers = providers
        self.cache = cache

    # -- public API (SPEC §4.2) -------------------------------------------------
    def extract(
        self, schema: type[M], text: str | None, images: list[bytes] | None = None, *, instructions: str = ""
    ) -> ExtractionResult:
        if not text and not images:
            raise ValueError("extract needs text or images")
        prompt = (
            f"{instructions}\n\nJSON schema:\n{json.dumps(schema.model_json_schema())}\n\n"
            f"Document text:\n{text or '(see attached page images)'}"
        ).strip()
        return self._run(EXTRACT_SYSTEM, prompt, images, schema)

    def generate_json(self, *, system: str, prompt: str, schema: type[M]) -> ExtractionResult:
        return self._run(system, prompt, None, schema)

    # -- internals ---------------------------------------------------------------
    def _run(self, system: str, prompt: str, images: list[bytes] | None, schema: type[M]) -> ExtractionResult:
        phash = prompt_hash(system, prompt, images, schema.__name__)
        errors: list[str] = []
        for p in self.providers:
            if images and not p.supports_images:
                errors.append(f"{p.name}: skipped (no image support)")
                continue
            if self.cache:
                hit = self.cache.get(p.name, p.model, phash)
                if hit is not None:
                    try:
                        return ExtractionResult(schema.model_validate(hit), p.name, p.model, cached=True)
                    except ValidationError:
                        pass  # stale entry for an older schema: ignore it
            try:
                result = self._call_and_validate(p, system, prompt, images, schema)
            except ProviderError as e:
                errors.append(str(e))
                continue
            if self.cache:
                self.cache.set(p.name, p.model, phash, result.data.model_dump(mode="json"))
            return result
        raise AllProvidersFailed("; ".join(errors))

    @staticmethod
    def _validate(reply: str, schema: type[M]) -> M:
        return schema.model_validate(parse_json(reply))

    def _call_and_validate(
        self, p: Provider, system: str, prompt: str, images: list[bytes] | None, schema: type[M]
    ) -> ExtractionResult:
        reply = p.generate(system=system, prompt=prompt, images=images)
        try:
            return ExtractionResult(self._validate(reply, schema), p.name, p.model)
        except (ValueError, ValidationError) as first:
            repair = (
                f"{prompt}\n\nYour previous reply was not valid ({type(first).__name__}). Reply again with ONLY "
                "one JSON object that matches the schema. No prose, no code fences."
            )
            reply2 = p.generate(system=system, prompt=repair, images=images)
            try:
                return ExtractionResult(self._validate(reply2, schema), p.name, p.model, repaired=True)
            except (ValueError, ValidationError) as second:
                raise LLMValidationError(
                    f"{p.name}: reply still invalid after one repair retry ({type(second).__name__})"
                ) from second
