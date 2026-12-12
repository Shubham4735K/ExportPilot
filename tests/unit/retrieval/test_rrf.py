"""Unit tests for Reciprocal Rank Fusion (PLAN V2)."""

from __future__ import annotations

import pytest

from app.retrieval.rrf import DEFAULT_RRF_K, reciprocal_rank_fusion


def test_rrf_combines_multiple_rankings_with_expected_scores():
    res = reciprocal_rank_fusion([[10, 20, 30], [20, 10, 40], [20, 50]], k=60)
    by_id = {r.chunk_id: r for r in res}
    # chunk 20 is rank 2 + rank 1 + rank 1 -> highest score
    assert res[0].chunk_id == 20
    assert by_id[20].score == pytest.approx(1 / 62 + 1 / 61 + 1 / 61)
    assert by_id[20].ranks == (2, 1, 1)
    assert by_id[10].score == pytest.approx(1 / 61 + 1 / 62)
    assert by_id[10].ranks == (1, 2, None)


def test_rrf_ignores_duplicate_ids_within_single_list():
    res = reciprocal_rank_fusion([[1, 1, 2], [2, 1]], k=60)
    by_id = {r.chunk_id: r for r in res}
    assert by_id[1].ranks == (1, 2)
    assert by_id[2].ranks == (2, 1)
    assert by_id[1].score == pytest.approx(by_id[2].score)


def test_rrf_handles_empty_inputs_and_validates_params():
    assert reciprocal_rank_fusion([]) == []
    assert reciprocal_rank_fusion([[], []]) == []
    with pytest.raises(ValueError):
        reciprocal_rank_fusion([[1]], k=0)
    with pytest.raises(ValueError):
        reciprocal_rank_fusion([[1], [2]], weights=[1.0])


def test_rrf_default_k_is_60():
    assert DEFAULT_RRF_K == 60
