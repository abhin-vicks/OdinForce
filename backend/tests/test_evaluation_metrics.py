from math import log2

import pytest

from backend.evaluation.metrics import (
    evaluate_query,
    mean_reciprocal_rank,
    ndcg_at_k,
    precision_at_k,
    recall_at_k,
    reciprocal_rank_at_k,
)


@pytest.fixture
def relevance():
    return {
        "chunk_A": 2,
        "chunk_B": 1,
        "chunk_C": 1,
    }


def test_precision_at_k(relevance):
    retrieved = ["chunk_X", "chunk_B", "chunk_A"]

    assert precision_at_k(retrieved, relevance, k=3) == pytest.approx(2 / 3)


def test_recall_at_k(relevance):
    retrieved = ["chunk_X", "chunk_B", "chunk_A"]

    assert recall_at_k(retrieved, relevance, k=3) == pytest.approx(2 / 3)


def test_reciprocal_rank_at_k(relevance):
    retrieved = ["chunk_X", "chunk_B", "chunk_A"]

    assert reciprocal_rank_at_k(retrieved, relevance, k=3) == pytest.approx(1 / 2)


def test_ndcg_at_k(relevance):
    retrieved = ["chunk_X", "chunk_B", "chunk_A"]

    actual = ndcg_at_k(retrieved, relevance, k=3)

    # Retrieved order: non-relevant, grade 1, grade 2.
    dcg = (1 / log2(3)) + (3 / log2(4))

    # Ideal order: grade 2, grade 1, grade 1.
    idcg = 3 + (1 / log2(3)) + (1 / log2(4))

    assert actual == pytest.approx(dcg / idcg)


def test_perfect_ranking_has_perfect_metrics(relevance):
    retrieved = ["chunk_A", "chunk_B", "chunk_C"]

    assert precision_at_k(retrieved, relevance, 3) == pytest.approx(1.0)
    assert recall_at_k(retrieved, relevance, 3) == pytest.approx(1.0)
    assert reciprocal_rank_at_k(retrieved, relevance, 3) == pytest.approx(1.0)
    assert ndcg_at_k(retrieved, relevance, 3) == pytest.approx(1.0)


def test_no_relevant_results_return_zero(relevance):
    retrieved = ["chunk_X", "chunk_Y"]

    assert precision_at_k(retrieved, relevance, 2) == 0.0
    assert recall_at_k(retrieved, relevance, 2) == 0.0
    assert reciprocal_rank_at_k(retrieved, relevance, 2) == 0.0
    assert ndcg_at_k(retrieved, relevance, 2) == 0.0


def test_mrr_averages_reciprocal_ranks():
    rankings = [
        ["chunk_X", "chunk_A"],  # Reciprocal rank = 1/2
        ["chunk_B"],             # Reciprocal rank = 1
    ]

    judgments = [
        {"chunk_A": 2},
        {"chunk_B": 2},
    ]

    assert mean_reciprocal_rank(
        rankings,
        judgments,
        k=3,
    ) == pytest.approx(0.75)


def test_evaluate_query_returns_all_metrics(relevance):
    retrieved = ["chunk_A", "chunk_B", "chunk_X"]

    results = evaluate_query(retrieved, relevance, k=3)

    assert set(results) == {
        "precision@3",
        "recall@3",
        "rr@3",
        "ndcg@3",
    }


def test_metrics_reject_invalid_k(relevance):
    with pytest.raises(ValueError):
        precision_at_k(["chunk_A"], relevance, k=0)

    with pytest.raises(ValueError):
        ndcg_at_k(["chunk_A"], relevance, k=-1)


def test_mrr_rejects_mismatched_inputs():
    with pytest.raises(ValueError):
        mean_reciprocal_rank(
            rankings=[["chunk_A"]],
            relevance_judgments=[],
            k=3,
        )
