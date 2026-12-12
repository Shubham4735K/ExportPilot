"""Retrieval data models (PLAN §6.3, SPEC §5.2)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class Chunk(BaseModel):
    """One retrievable corpus chunk produced by V1 and returned by V2 hybrid search."""

    model_config = ConfigDict(extra="ignore")

    id: int
    chunk_key: str
    source_doc: str
    scheme: str
    schemes: list[str] = Field(default_factory=list)
    doc_kind: str = ""
    authority: str = "rule_source"
    notification_no: str | None = None
    notification_date: str | None = None
    effective_from: str | None = None
    effective_to: str | None = None
    section_path: str = ""
    para_refs: list[str] = Field(default_factory=list)
    page_from: int = Field(ge=1)
    page_to: int = Field(ge=1)
    chunk_type: str = "prose"
    text: str
    embed_text: str = ""
    n_tokens: int = 0
    text_layer: str = "native"
    ocr_review_required: bool = False
    ocr_warnings: list[str] = Field(default_factory=list)
    content_sha256: str = ""

    # Retrieval diagnostics populated during search
    score: float = 0.0
    vector_rank: int | None = None
    fts_en_rank: int | None = None
    fts_simple_rank: int | None = None
