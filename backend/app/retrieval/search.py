"""Hybrid retrieval: 384-d cosine vector search + dual PostgreSQL/BM25 FTS + RRF (PLAN V2, SPEC §4.1/§5.2)."""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path
from typing import Protocol

import numpy as np

from app.config import REPO_ROOT, get_settings
from app.models import Scheme

from .embeddings import Embedder, get_embedder
from .fts import Bm25Index, build_pg_fts_query
from .models import Chunk
from .rrf import DEFAULT_RRF_K, reciprocal_rank_fusion

logger = logging.getLogger(__name__)

DEFAULT_CHUNKS_PATH = REPO_ROOT / "data" / "processed" / "chunks.jsonl"
TOP_CANDIDATES_PER_CHANNEL = 20


class Retriever(Protocol):
    def search(
        self,
        query: str,
        *,
        scheme: Scheme | str | None = None,
        source_doc: str | None = None,
        authority: str | None = None,
        chunk_type: str | None = None,
        k: int = 5,
    ) -> list[Chunk]: ...

    def get_chunk(self, chunk_id: int) -> Chunk | None: ...


def load_chunks_jsonl(path: Path) -> list[Chunk]:
    if not path.exists():
        return []
    chunks: list[Chunk] = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            stripped = line.strip()
            if stripped:
                chunks.append(Chunk.model_validate(json.loads(stripped)))
    return chunks


def _matches_filters(
    chunk: Chunk,
    *,
    scheme: str | None,
    source_doc: str | None,
    authority: str | None,
    chunk_type: str | None,
) -> bool:
    if scheme is not None:
        if chunk.scheme != scheme and scheme not in chunk.schemes:
            return False
    if source_doc is not None and chunk.source_doc != source_doc:
        return False
    if authority is not None and chunk.authority != authority:
        return False
    if chunk_type is not None and chunk.chunk_type != chunk_type:
        return False
    return True


class InMemoryHybridRetriever:
    """Hybrid retriever over loaded Chunk objects (384-d vector cosine + BM25 english/simple + RRF).

    Used when PostgreSQL + pgvector is not running (e.g. local dev/tests) while preserving the exact
    ``Retriever`` interface and RRF semantics.
    """

    def __init__(
        self,
        chunks: Sequence[Chunk],
        *,
        embedder: Embedder | None = None,
        rrf_k: int = DEFAULT_RRF_K,
        candidate_k: int = TOP_CANDIDATES_PER_CHANNEL,
        embeddings: np.ndarray | None = None,
    ) -> None:
        self._chunks = list(chunks)
        self._by_id: dict[int, Chunk] = {c.id: c for c in self._chunks}
        self._by_key: dict[str, Chunk] = {c.chunk_key: c for c in self._chunks}
        self._embedder = embedder or get_embedder()
        self._rrf_k = rrf_k
        self._candidate_k = candidate_k

        ids = [c.id for c in self._chunks]
        fts_texts = [f"{c.section_path}\n{c.section_path}\n{c.notification_no or ''}\n{c.text}" for c in self._chunks]
        embed_texts = [c.embed_text or c.text for c in self._chunks]
        self._fts_en = Bm25Index(ids, fts_texts, config="english")
        self._fts_simple = Bm25Index(ids, fts_texts, config="simple")

        if embeddings is not None:
            if embeddings.shape != (len(self._chunks), self._embedder.dim):
                raise ValueError(
                    f"embeddings shape {embeddings.shape} != expected ({len(self._chunks)}, {self._embedder.dim})"
                )
            self._embeddings = embeddings.astype(np.float32)
        elif self._chunks:
            self._embeddings = self._embedder.embed_passages(embed_texts)
        else:
            self._embeddings = np.zeros((0, self._embedder.dim), dtype=np.float32)

    @classmethod
    def from_jsonl(cls, path: Path, **kwargs) -> InMemoryHybridRetriever:
        chunks = load_chunks_jsonl(path)
        return cls(chunks, **kwargs)

    @property
    def chunks(self) -> list[Chunk]:
        return list(self._chunks)

    @property
    def embedder(self) -> Embedder:
        return self._embedder

    def get_chunk(self, chunk_id: int) -> Chunk | None:
        return self._by_id.get(chunk_id)

    def get_by_key(self, chunk_key: str) -> Chunk | None:
        return self._by_key.get(chunk_key)

    def search(
        self,
        query: str,
        *,
        scheme: Scheme | str | None = None,
        source_doc: str | None = None,
        authority: str | None = None,
        chunk_type: str | None = None,
        k: int = 5,
    ) -> list[Chunk]:
        if not query or not query.strip() or k <= 0 or not self._chunks:
            return []

        allowed_indices: list[int] = [
            idx
            for idx, c in enumerate(self._chunks)
            if _matches_filters(c, scheme=scheme, source_doc=source_doc, authority=authority, chunk_type=chunk_type)
        ]
        if not allowed_indices:
            return []
        allowed_ids = {self._chunks[idx].id for idx in allowed_indices}

        # 1. Vector cosine top-N
        q_vec = self._embedder.embed_query(query)
        vec_ids: list[int] = []
        if float(np.linalg.norm(q_vec)) > 0.0:
            sub_emb = self._embeddings[allowed_indices]
            sims = sub_emb @ q_vec
            order = np.argsort(-sims, kind="stable")[: self._candidate_k]
            vec_ids = [self._chunks[allowed_indices[int(pos)]].id for pos in order if float(sims[int(pos)]) > 0.0]

        # 2. FTS english & simple top-N
        en_ids = self._fts_en.search(query, allowed_ids=allowed_ids, limit=self._candidate_k)
        simple_ids = self._fts_simple.search(query, allowed_ids=allowed_ids, limit=self._candidate_k)

        if not (vec_ids or en_ids or simple_ids):
            return []

        fused = reciprocal_rank_fusion([vec_ids, en_ids, simple_ids], k=self._rrf_k)
        if scheme is not None:
            # Prefer chunks whose primary manifest scheme matches while preserving cross-scheme hits (e.g. FTP 4.55 -> RoDTEP)
            fused.sort(
                key=lambda r: (
                    -(r.score * (1.15 if self._by_id[r.chunk_id].scheme == scheme else 1.0)),
                    r.chunk_id,
                )
            )
        results: list[Chunk] = []
        for item in fused[:k]:
            base = self._by_id[item.chunk_id]
            results.append(
                base.model_copy(
                    update={
                        "score": round(item.score, 6),
                        "vector_rank": item.ranks[0],
                        "fts_en_rank": item.ranks[1],
                        "fts_simple_rank": item.ranks[2],
                    }
                )
            )
        return results


class PgVectorHybridRetriever:
    """PostgreSQL + pgvector + FTS (english + simple) + RRF retriever against ``migrations/001_init.sql``."""

    def __init__(
        self,
        database_url: str,
        *,
        embedder: Embedder | None = None,
        rrf_k: int = DEFAULT_RRF_K,
        candidate_k: int = TOP_CANDIDATES_PER_CHANNEL,
    ) -> None:
        self._database_url = database_url
        self._embedder = embedder or get_embedder()
        self._rrf_k = rrf_k
        self._candidate_k = candidate_k

    def _connect(self):
        try:
            import psycopg
        except ImportError as exc:
            raise RuntimeError("psycopg is required for PgVectorHybridRetriever; install exportpilot[db]") from exc
        return psycopg.connect(self._database_url)

    @staticmethod
    def _build_filters(
        *,
        scheme: str | None,
        source_doc: str | None,
    ) -> tuple[str, list]:
        clauses: list[str] = []
        params: list = []
        if scheme is not None:
            clauses.append("scheme = %s")
            params.append(scheme)
        if source_doc is not None:
            clauses.append("source_doc = %s")
            params.append(source_doc)
        return (" AND ".join(clauses), params)

    def get_chunk(self, chunk_id: int) -> Chunk | None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT id, source_doc, scheme, section_path, page_from, page_to, text FROM chunks WHERE id = %s",
                (chunk_id,),
            )
            row = cur.fetchone()
        if row is None:
            return None
        return self._row_to_chunk(row)

    @staticmethod
    def _row_to_chunk(row: tuple) -> Chunk:
        cid, source_doc, scheme, section_path, page_from, page_to, text = row
        return Chunk(
            id=cid,
            chunk_key=f"pg:{cid}",
            source_doc=source_doc,
            scheme=scheme or "",
            schemes=[scheme] if scheme else [],
            section_path=section_path or "",
            page_from=page_from or 1,
            page_to=page_to or page_from or 1,
            text=text,
        )

    def search(
        self,
        query: str,
        *,
        scheme: Scheme | str | None = None,
        source_doc: str | None = None,
        authority: str | None = None,
        chunk_type: str | None = None,
        k: int = 5,
    ) -> list[Chunk]:
        if not query or not query.strip() or k <= 0:
            return []
        if authority is not None or chunk_type is not None:
            logger.debug(
                "PgVectorHybridRetriever schema 001_init.sql does not store authority/chunk_type; ignoring filter"
            )

        where_sql, filter_params = self._build_filters(scheme=scheme, source_doc=source_doc)
        q_vec = self._embedder.embed_query(query)
        vec_literal = "[" + ",".join(f"{float(v):.6f}" for v in q_vec) + "]"

        vec_where = f"WHERE embedding IS NOT NULL{' AND ' + where_sql if where_sql else ''}"
        vec_sql = f"SELECT id FROM chunks {vec_where} ORDER BY embedding <=> %s::vector ASC, id ASC LIMIT %s"
        en_sql = build_pg_fts_query(config="english", where_sql=where_sql)
        simple_sql = build_pg_fts_query(config="simple", where_sql=where_sql)

        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(vec_sql, [*filter_params, vec_literal, self._candidate_k])
            vec_ids = [r[0] for r in cur.fetchall()]

            cur.execute(en_sql, [query, *filter_params, query, self._candidate_k])
            en_ids = [r[0] for r in cur.fetchall()]

            cur.execute(simple_sql, [query, *filter_params, query, self._candidate_k])
            simple_ids = [r[0] for r in cur.fetchall()]

            fused = reciprocal_rank_fusion([vec_ids, en_ids, simple_ids], k=self._rrf_k)
            top = fused[:k]
            if not top:
                return []
            top_ids = [r.chunk_id for r in top]
            cur.execute(
                "SELECT id, source_doc, scheme, section_path, page_from, page_to, text FROM chunks WHERE id = ANY(%s)",
                (top_ids,),
            )
            rows_by_id = {row[0]: self._row_to_chunk(row) for row in cur.fetchall()}

        results: list[Chunk] = []
        for item in top:
            base = rows_by_id.get(item.chunk_id)
            if base is None:
                continue
            results.append(
                base.model_copy(
                    update={
                        "score": round(item.score, 6),
                        "vector_rank": item.ranks[0],
                        "fts_en_rank": item.ranks[1],
                        "fts_simple_rank": item.ranks[2],
                    }
                )
            )
        return results


@lru_cache(maxsize=2)
def get_default_retriever(chunks_path: str | None = None) -> Retriever:
    settings = get_settings()
    backend_pref = os.environ.get("EXPORTPILOT_RETRIEVER", "auto").strip().lower()
    if backend_pref == "postgres" and settings.database_url:
        return PgVectorHybridRetriever(settings.database_url)
    path = Path(chunks_path) if chunks_path else (settings.data_dir / "processed" / "chunks.jsonl")
    if not path.exists() and DEFAULT_CHUNKS_PATH.exists():
        path = DEFAULT_CHUNKS_PATH
    return InMemoryHybridRetriever.from_jsonl(path)


def search(
    query: str,
    scheme: Scheme | str | None = None,
    k: int = 5,
    *,
    source_doc: str | None = None,
    authority: str | None = None,
    chunk_type: str | None = None,
    retriever: Retriever | None = None,
) -> list[Chunk]:
    """Top-level retrieval contract (PLAN §6.3): ``search(q, scheme=None, k=5) -> list[Chunk]``."""
    ret = retriever or get_default_retriever()
    return ret.search(
        query,
        scheme=scheme,
        source_doc=source_doc,
        authority=authority,
        chunk_type=chunk_type,
        k=k,
    )
