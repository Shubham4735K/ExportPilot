"""Reciprocal Rank Fusion (RRF) for combining vector and full-text search rankings (SPEC §4.1, PLAN V2)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

DEFAULT_RRF_K = 60


@dataclass(frozen=True)
class RrfResult:
    chunk_id: int
    score: float
    ranks: tuple[int | None, ...]  # 1-based rank in each input list (None if absent)


def reciprocal_rank_fusion(
    rankings: Sequence[Sequence[int]],
    *,
    k: int = DEFAULT_RRF_K,
    weights: Sequence[float] | None = None,
) -> list[RrfResult]:
    """Combine multiple ranked lists of chunk IDs using Reciprocal Rank Fusion.

    Formula per list i: ``score += weight_i / (k + rank_i)`` with 1-based ``rank_i``.
    Duplicate IDs within a single ranking keep their first (best) rank.
    """
    if k < 1:
        raise ValueError(f"RRF constant k must be >= 1, got {k}")
    if not rankings:
        return []
    if weights is None:
        w = [1.0] * len(rankings)
    else:
        if len(weights) != len(rankings):
            raise ValueError(f"weights length ({len(weights)}) must match rankings length ({len(rankings)})")
        w = list(weights)

    n_lists = len(rankings)
    per_id_ranks: dict[int, list[int | None]] = {}
    scores: dict[int, float] = {}

    for list_idx, ranked_ids in enumerate(rankings):
        seen_in_list: set[int] = set()
        rank = 0
        for cid in ranked_ids:
            if cid in seen_in_list:
                continue
            seen_in_list.add(cid)
            rank += 1
            if cid not in per_id_ranks:
                per_id_ranks[cid] = [None] * n_lists
                scores[cid] = 0.0
            per_id_ranks[cid][list_idx] = rank
            scores[cid] += w[list_idx] / (k + rank)

    results = [RrfResult(chunk_id=cid, score=scores[cid], ranks=tuple(ranks)) for cid, ranks in per_id_ranks.items()]
    results.sort(
        key=lambda r: (
            -r.score,
            min(rk for rk in r.ranks if rk is not None),
            r.chunk_id,
        )
    )
    return results
