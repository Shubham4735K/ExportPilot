"""LLM adapter contract (SPEC §4.2). The LLM only extracts and explains; it never decides eligibility,
computes an amount or picks a rate (CLAUDE.md rule 1)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol, TypeVar, runtime_checkable

from pydantic import BaseModel

M = TypeVar("M", bound=BaseModel)


class LLMError(Exception):
    """Base class for every adapter failure."""


class ProviderError(LLMError):
    """One provider failed (network, 429/5xx, auth, empty reply). The client fails over to the next one."""

    def __init__(self, message: str, *, provider: str = "", status: int | None = None):
        super().__init__(message)
        self.provider = provider
        self.status = status


class LLMValidationError(LLMError):
    """The reply was not valid JSON for the schema, even after the single repair retry. Fail loudly."""


class AllProvidersFailed(LLMError):
    """Every configured provider raised ProviderError."""


@dataclass(frozen=True)
class ExtractionResult:
    data: BaseModel
    provider: str
    model: str
    cached: bool = False
    repaired: bool = False


@runtime_checkable
class Provider(Protocol):
    """A raw text-in / text-out backend (JSON mode by default). No validation or caching here."""

    name: str
    model: str
    supports_images: bool

    def generate(
        self, *, system: str, prompt: str, images: list[bytes] | None = None, json_mode: bool = True
    ) -> str: ...


@runtime_checkable
class LLMClient(Protocol):
    def extract(
        self,
        schema: type[M],
        text: str | None,
        images: list[bytes] | None = None,
        *,
        instructions: str = "",
    ) -> ExtractionResult: ...

    def generate_json(self, *, system: str, prompt: str, schema: type[M]) -> ExtractionResult:
        """Generic validated JSON call. V5 `explain()` builds on this."""
        ...


JsonDict = dict[str, Any]
