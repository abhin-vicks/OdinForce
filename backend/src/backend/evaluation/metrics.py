from collections.abc import Mapping, Sequence
from math import log2
import re


def _validate_k(k: int) -> None:
    if k <= 0:
        raise ValueError("k must be greater than 0")


def precision_at_k(
    retrieved_ids: Sequence[str],
    relevance: Mapping[str, int],
    k: int,
) -> float:
    """Fraction of the top-k retrieved chunks that are relevant."""
    _validate_k(k)

    top_k = retrieved_ids[:k]

    relevant_count = sum(
        1
        for chunk_id in top_k
        if relevance.get(chunk_id, 0) > 0
    )

    return relevant_count / k


def recall_at_k(
    retrieved_ids: Sequence[str],
    relevance: Mapping[str, int],
    k: int,
) -> float:
    """Fraction of all known relevant chunks found in the top-k results."""
    _validate_k(k)

    total_relevant = sum(
        1 for grade in relevance.values() if grade > 0
    )

    if total_relevant == 0:
        return 0.0

    relevant_retrieved = sum(
        1
        for chunk_id in retrieved_ids[:k]
        if relevance.get(chunk_id, 0) > 0
    )

    return relevant_retrieved / total_relevant


def reciprocal_rank_at_k(
    retrieved_ids: Sequence[str],
    relevance: Mapping[str, int],
    k: int,
) -> float:
    """Reciprocal rank of the first relevant result within the top k."""
    _validate_k(k)

    for rank, chunk_id in enumerate(retrieved_ids[:k], start=1):
        if relevance.get(chunk_id, 0) > 0:
            return 1.0 / rank

    return 0.0


def ndcg_at_k(
    retrieved_ids: Sequence[str],
    relevance: Mapping[str, int],
    k: int,
) -> float:
    """
    Normalized Discounted Cumulative Gain at k.

    Uses exponential gain: 2^relevance - 1.
    Higher relevance grades receive greater reward.
    """
    _validate_k(k)

    def gain(grade: int) -> float:
        return (2**grade) - 1

    # DCG: reward relevant results according to their ranking.
    dcg = sum(
        gain(relevance.get(chunk_id, 0)) / log2(rank + 1)
        for rank, chunk_id in enumerate(retrieved_ids[:k], start=1)
    )

    # IDCG: best possible ranking of all known relevant results.
    ideal_grades = sorted(
        (grade for grade in relevance.values() if grade > 0),
        reverse=True,
    )[:k]

    idcg = sum(
        gain(grade) / log2(rank + 1)
        for rank, grade in enumerate(ideal_grades, start=1)
    )

    if idcg == 0:
        return 0.0

    return dcg / idcg


def mean_reciprocal_rank(
    rankings: Sequence[Sequence[str]],
    relevance_judgments: Sequence[Mapping[str, int]],
    k: int,
) -> float:
    """Average reciprocal rank across multiple evaluation questions."""
    _validate_k(k)

    if len(rankings) != len(relevance_judgments):
        raise ValueError(
            "Each ranking must have corresponding relevance judgments"
        )

    if not rankings:
        return 0.0

    reciprocal_ranks = [
        reciprocal_rank_at_k(ranking, relevance, k)
        for ranking, relevance in zip(rankings, relevance_judgments)
    ]

    return sum(reciprocal_ranks) / len(reciprocal_ranks)


def evaluate_query(
    retrieved_ids: Sequence[str],
    relevance: Mapping[str, int],
    k: int,
) -> dict[str, float]:
    """Calculate all per-query retrieval metrics."""
    return {
        f"precision@{k}": precision_at_k(retrieved_ids, relevance, k),
        f"recall@{k}": recall_at_k(retrieved_ids, relevance, k),
        f"rr@{k}": reciprocal_rank_at_k(retrieved_ids, relevance, k),
        f"ndcg@{k}": ndcg_at_k(retrieved_ids, relevance, k),
    }


def citation_accuracy(answer: str, source_count: int) -> float:
    """Fraction of explicit [Source N] citations that refer to supplied sources."""
    references = [int(value) for value in re.findall(r"\[Source\s+(\d+)\]", answer, flags=re.IGNORECASE)]
    if not references:
        return 0.0
    return sum(1 for value in references if 1 <= value <= source_count) / len(references)
