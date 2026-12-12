"""Hybrid retrieval and citation resolution package (PLAN V2, V4, §6.3)."""

from .citations import (
    TEXT_LAYER_EXCEPTIONS,
    CitationResolutionError,
    CitationResolver,
    CitationVerification,
    extract_supporting_quote,
    resolve_citation,
)
from .embeddings import (
    BGE_MODEL_NAME,
    BGE_QUERY_PREFIX,
    EMBEDDING_DIM,
    BgeSmallEmbedder,
    Embedder,
    EmbedderUnavailableError,
    HashedNgramEmbedder,
    get_embedder,
)
from .eval import CaseEvalResult, EvalCase, RetrievalEvalSummary, evaluate_retrieval, is_relevant_chunk, load_eval_cases
from .fts import Bm25Index, build_pg_fts_query, tokenize_english, tokenize_simple
from .models import Chunk
from .rrf import DEFAULT_RRF_K, RrfResult, reciprocal_rank_fusion
from .search import (
    DEFAULT_CHUNKS_PATH,
    InMemoryHybridRetriever,
    PgVectorHybridRetriever,
    Retriever,
    get_default_retriever,
    load_chunks_jsonl,
    search,
)

__all__ = [
    "BGE_MODEL_NAME",
    "BGE_QUERY_PREFIX",
    "Bm25Index",
    "BgeSmallEmbedder",
    "CaseEvalResult",
    "Chunk",
    "CitationResolutionError",
    "CitationResolver",
    "CitationVerification",
    "DEFAULT_CHUNKS_PATH",
    "DEFAULT_RRF_K",
    "EMBEDDING_DIM",
    "Embedder",
    "EmbedderUnavailableError",
    "EvalCase",
    "HashedNgramEmbedder",
    "InMemoryHybridRetriever",
    "PgVectorHybridRetriever",
    "RetrievalEvalSummary",
    "Retriever",
    "RrfResult",
    "TEXT_LAYER_EXCEPTIONS",
    "build_pg_fts_query",
    "evaluate_retrieval",
    "extract_supporting_quote",
    "get_default_retriever",
    "get_embedder",
    "is_relevant_chunk",
    "load_chunks_jsonl",
    "load_eval_cases",
    "reciprocal_rank_fusion",
    "resolve_citation",
    "search",
    "tokenize_english",
    "tokenize_simple",
]
