"""Full-text search helpers: local BM25 (english + simple) and PostgreSQL tsvector query builders."""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Sequence

_ENGLISH_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "but",
        "by",
        "for",
        "from",
        "has",
        "have",
        "he",
        "in",
        "is",
        "it",
        "its",
        "of",
        "on",
        "or",
        "shall",
        "that",
        "the",
        "their",
        "there",
        "these",
        "this",
        "to",
        "under",
        "was",
        "were",
        "which",
        "who",
        "will",
        "with",
    }
)

_SIMPLE_TOKEN_RE = re.compile(r"[a-z0-9]+(?:[./-][a-z0-9]+)*")
_EN_WORD_RE = re.compile(r"[a-z0-9]+")


def tokenize_simple(text: str) -> list[str]:
    """Mirror PostgreSQL ``simple`` text search: lowercase tokens preserving codes, plus adjacent bigrams."""
    if not text:
        return []
    raw = _SIMPLE_TOKEN_RE.findall(text.lower())
    out: list[str] = []
    parts_seq: list[str] = []
    for tok in raw:
        out.append(tok)
        if any(sep in tok for sep in ("/", "-", ".")):
            subparts = [part for part in re.split(r"[./-]+", tok) if part]
            out.extend(subparts)
            parts_seq.extend(subparts)
        else:
            parts_seq.append(tok)
    bigrams = [f"{a}_{b}" for a, b in zip(parts_seq, parts_seq[1:], strict=False)]
    return out + bigrams


def _stem_english(word: str) -> str:
    if len(word) <= 3:
        return word
    for suffix in (
        "ations",
        "ation",
        "ments",
        "ment",
        "ities",
        "ity",
        "ings",
        "ing",
        "ied",
        "ies",
        "ed",
        "es",
        "ly",
        "s",
    ):
        if len(word) > len(suffix) + 2 and word.endswith(suffix):
            return word[: -len(suffix)]
    return word


def tokenize_english(text: str) -> list[str]:
    """Mirror PostgreSQL ``english`` text search: lowercase, stopword removal, stemming, plus adjacent bigrams."""
    if not text:
        return []
    unigrams: list[str] = []
    for tok in _EN_WORD_RE.findall(text.lower()):
        if tok in _ENGLISH_STOPWORDS:
            continue
        unigrams.append(_stem_english(tok))
    bigrams = [f"{a}_{b}" for a, b in zip(unigrams, unigrams[1:], strict=False)]
    return unigrams + bigrams


class Bm25Index:
    """In-memory BM25 index over tokenized documents, parameterized by tokenizer."""

    def __init__(self, doc_ids: Sequence[int], texts: Sequence[str], *, config: str = "english") -> None:
        if len(doc_ids) != len(texts):
            raise ValueError("doc_ids and texts must have equal length")
        self.config = config
        self._tokenize = tokenize_english if config == "english" else tokenize_simple
        self._doc_ids = list(doc_ids)
        self._doc_freqs: list[Counter[str]] = []
        self._doc_lens: list[int] = []
        self._df: Counter[str] = Counter()

        for txt in texts:
            toks = self._tokenize(txt)
            tf = Counter(toks)
            self._doc_freqs.append(tf)
            self._doc_lens.append(len(toks))
            for term in tf:
                self._df[term] += 1

        self._n_docs = len(doc_ids)
        self._avgdl = (sum(self._doc_lens) / self._n_docs) if self._n_docs else 1.0

    def search(
        self,
        query: str,
        *,
        allowed_ids: set[int] | None = None,
        limit: int = 20,
        k1: float = 1.5,
        b: float = 0.75,
    ) -> list[int]:
        q_terms = list(dict.fromkeys(self._tokenize(query)))
        if not q_terms or self._n_docs == 0:
            return []

        scored: list[tuple[float, int]] = []
        for idx, cid in enumerate(self._doc_ids):
            if allowed_ids is not None and cid not in allowed_ids:
                continue
            tf_map = self._doc_freqs[idx]
            dl = self._doc_lens[idx]
            score = 0.0
            for term in q_terms:
                tf = tf_map.get(term, 0)
                if tf == 0:
                    continue
                df = self._df.get(term, 0)
                idf = math.log((self._n_docs - df + 0.5) / (df + 0.5) + 1.0)
                denom = tf + k1 * (1.0 - b + b * (dl / self._avgdl))
                score += idf * (tf * (k1 + 1.0) / denom)
            if score > 0.0:
                scored.append((score, cid))

        scored.sort(key=lambda item: (-item[0], item[1]))
        return [cid for _, cid in scored[:limit]]


def build_pg_fts_query(
    *,
    config: str,
    where_sql: str,
) -> str:
    """Build a parameterized PostgreSQL FTS query against ``chunks`` (``tsv_en`` / ``tsv_simple``)."""
    col = "tsv_en" if config == "english" else "tsv_simple"
    ts_fn = "websearch_to_tsquery" if config == "english" else "plainto_tsquery"
    extra = f" AND ({where_sql})" if where_sql else ""
    return (
        f"SELECT id FROM chunks "
        f"WHERE {col} @@ {ts_fn}('{config}', %s){extra} "
        f"ORDER BY ts_rank_cd({col}, {ts_fn}('{config}', %s)) DESC, id ASC "
        f"LIMIT %s"
    )
