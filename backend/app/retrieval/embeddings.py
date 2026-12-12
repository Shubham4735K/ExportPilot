"""384-dimensional embeddings for ExportPilot RAG (SPEC §4.1).

Uses ``BAAI/bge-small-en-v1.5`` (384-d) with the required query-only instruction prefix when
``sentence-transformers`` or ``fastembed`` and local/cached model weights are available. When those
optional dependencies or weights are absent (e.g. offline/minimal environments), falls back to a
deterministic 384-d L2-normalized feature-hashing embedder behind the exact same ``Embedder`` interface.
"""

from __future__ import annotations

import hashlib
import logging
import math
import os
import re
from collections import Counter
from collections.abc import Sequence
from typing import Protocol

import numpy as np

logger = logging.getLogger(__name__)

EMBEDDING_DIM = 384
BGE_MODEL_NAME = "BAAI/bge-small-en-v1.5"
BGE_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "

_WORD_RE = re.compile(r"[a-z0-9]+(?:[./-][a-z0-9]+)*")


class EmbedderUnavailableError(RuntimeError):
    """Raised when BGE-small is explicitly requested but cannot be loaded."""


class Embedder(Protocol):
    dim: int
    model_name: str

    def embed_passages(self, texts: Sequence[str]) -> np.ndarray: ...

    def embed_query(self, query: str) -> np.ndarray: ...


def _l2_normalize_rows(mat: np.ndarray) -> np.ndarray:
    if mat.size == 0:
        return mat.astype(np.float32)
    norms = np.linalg.norm(mat, axis=1, keepdims=True)
    safe = np.where(norms > 0.0, norms, 1.0)
    return (mat / safe).astype(np.float32)


class BgeSmallEmbedder:
    """Wrapper around BAAI/bge-small-en-v1.5 (384-d, CPU, query prefix on queries only)."""

    dim = EMBEDDING_DIM
    model_name = BGE_MODEL_NAME

    def __init__(self, *, local_files_only: bool = True) -> None:
        self._backend: str
        self._model: object
        try:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(
                BGE_MODEL_NAME,
                device="cpu",
                local_files_only=local_files_only,
            )
            self._backend = "sentence_transformers"
            return
        except Exception as st_exc:
            logger.debug("SentenceTransformer unavailable for %s: %s", BGE_MODEL_NAME, st_exc)

        try:
            from fastembed import TextEmbedding

            self._model = TextEmbedding(model_name=BGE_MODEL_NAME, local_files_only=local_files_only)
            self._backend = "fastembed"
            return
        except Exception as fe_exc:
            raise EmbedderUnavailableError(
                f"{BGE_MODEL_NAME} unavailable (neither sentence-transformers nor fastembed succeeded: {fe_exc})"
            ) from fe_exc

    def embed_passages(self, texts: Sequence[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        if self._backend == "sentence_transformers":
            arr = self._model.encode(list(texts), normalize_embeddings=True, show_progress_bar=False)  # type: ignore[attr-defined]
            return np.asarray(arr, dtype=np.float32)
        arr = list(self._model.embed(list(texts)))  # type: ignore[attr-defined]
        return _l2_normalize_rows(np.asarray(arr, dtype=np.float32))

    def embed_query(self, query: str) -> np.ndarray:
        clean = query.strip()
        if not clean:
            return np.zeros((self.dim,), dtype=np.float32)
        prefixed = f"{BGE_QUERY_PREFIX}{clean}"
        return self.embed_passages([prefixed])[0]


def _hash_feature(token: str, dim: int) -> tuple[int, float]:
    digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
    val = int.from_bytes(digest, "little")
    bucket = val % dim
    sign = 1.0 if ((val >> 16) & 1) == 0 else -1.0
    return bucket, sign


def _simple_stem(word: str) -> str:
    for suffix in (
        "ations",
        "ation",
        "ments",
        "ment",
        "ities",
        "ity",
        "ings",
        "ing",
        "edly",
        "ies",
        "es",
        "ed",
        "ly",
        "s",
    ):
        if len(word) > len(suffix) + 3 and word.endswith(suffix):
            return word[: -len(suffix)]
    return word


class HashedNgramEmbedder:
    """Deterministic 384-d L2-normalized local fallback embedder when BGE-small weights are unavailable."""

    dim = EMBEDDING_DIM
    model_name = "hashed-ngram-384-fallback"

    def _vectorize(self, text: str) -> np.ndarray:
        vec = np.zeros((self.dim,), dtype=np.float32)
        lower = text.lower()
        tokens = _WORD_RE.findall(lower)
        if not tokens:
            return vec

        counts: Counter[str] = Counter()
        for tok in tokens:
            is_num_list_item = tok.isdigit() and len(tok) == 4
            counts[f"w:{tok}"] += 0.35 if is_num_list_item else 1.0
            stem = _simple_stem(tok)
            if stem != tok:
                counts[f"st:{stem}"] += 0.8
            # Split compound tokens like 41/2026-27 or 6109.10.00 into subtokens
            if any(sep in tok for sep in ("/", "-", ".")):
                for part in re.split(r"[./-]+", tok):
                    if part:
                        counts[f"sub:{part}"] += 0.9
            if len(tok) >= 4 and tok.isalpha():
                padded = f"<{tok}>"
                for n in (3, 4):
                    for i in range(len(padded) - n + 1):
                        counts[f"c{n}:{padded[i : i + n]}"] += 0.15

        for a, b in zip(tokens, tokens[1:], strict=False):
            if a.isdigit() and b.isdigit():
                continue  # ignore tariff-item sequences like "8401, 8402, ..."
            weight = 1.6 if (any(ch.isdigit() for ch in a) != any(ch.isdigit() for ch in b)) else 0.9
            counts[f"bi:{a}_{b}"] += weight

        for feat, tf in counts.items():
            weight = 1.0 + math.log(tf) if tf > 1.0 else tf
            bucket, sign = _hash_feature(feat, self.dim)
            vec[bucket] += sign * weight

        norm = float(np.linalg.norm(vec))
        if norm > 0.0:
            vec /= norm
        return vec

    def embed_passages(self, texts: Sequence[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        mat = np.vstack([self._vectorize(t) for t in texts])
        return mat.astype(np.float32)

    def embed_query(self, query: str) -> np.ndarray:
        clean = query.strip()
        if clean.startswith(BGE_QUERY_PREFIX):
            clean = clean[len(BGE_QUERY_PREFIX) :].strip()
        if not clean:
            return np.zeros((self.dim,), dtype=np.float32)
        return self._vectorize(clean)


def get_embedder(mode: str | None = None, *, local_files_only: bool = True) -> Embedder:
    """Return BGE-small (384-d) when available, else the 384-d deterministic local fallback."""
    chosen = (mode or os.environ.get("EXPORTPILOT_EMBEDDER", "auto")).strip().lower()
    if chosen == "hash":
        return HashedNgramEmbedder()
    if chosen == "bge":
        return BgeSmallEmbedder(local_files_only=local_files_only)
    try:
        return BgeSmallEmbedder(local_files_only=local_files_only)
    except EmbedderUnavailableError as exc:
        logger.info("Using deterministic 384-d fallback embedder (%s)", exc)
        return HashedNgramEmbedder()
