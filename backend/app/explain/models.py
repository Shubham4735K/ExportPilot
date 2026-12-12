"""Explainability models (PLAN V5, SPEC §6.5, §7)."""

from __future__ import annotations

from pydantic import BaseModel, Field


class ExplainCitation(BaseModel):
    """Citation item matching the SPEC §7 ``POST /api/v1/ask`` contract."""

    chunk_id: int
    source_doc: str
    section_path: str
    page_from: int
    excerpt: str


class Explanation(BaseModel):
    """Grounded explanation returned by ``explain()`` (PLAN §6.3)."""

    answer: str
    citations: list[ExplainCitation] = Field(default_factory=list)
    grounded: bool
    verified_facts: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    used_fallback: bool = False
    rejected_reasons: list[str] = Field(default_factory=list)
