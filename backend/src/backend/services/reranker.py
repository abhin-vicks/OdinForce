import asyncio
import logging
from functools import lru_cache
from typing import Any, Sequence

from sentence_transformers import CrossEncoder


logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _load_cross_encoder(model_name: str) -> CrossEncoder:
    """Load one CPU cross-encoder and reuse it across requests."""
    return CrossEncoder(model_name, device="cpu")


def _rerank_sync(
    query: str,
    points: Sequence[Any],
    model_name: str,
) -> tuple[list[Any], dict[str, float]]:
    usable_points = [
        point
        for point in points
        if isinstance((point.payload or {}).get("text"), str)
        and (point.payload or {}).get("text", "").strip()
    ]
    if len(usable_points) < 2:
        return list(points), {}

    pairs = [
        (query, (point.payload or {}).get("text", ""))
        for point in usable_points
    ]
    encoder = _load_cross_encoder(model_name)
    raw_scores = encoder.predict(
        pairs,
        batch_size=16,
        show_progress_bar=False,
    )
    scores = [float(score) for score in raw_scores]
    if len(scores) != len(usable_points):
        raise ValueError(
            "Cross-encoder returned a different number of scores than candidates"
        )

    scored_points = list(zip(usable_points, scores, strict=True))
    scored_points.sort(key=lambda item: item[1], reverse=True)
    ranked_points = [point for point, _ in scored_points]
    scores_by_id = {
        str(point.id): score
        for point, score in scored_points
    }

    # Preserve any malformed points at the end rather than silently discarding
    # data returned by Qdrant. The normal indexing path always stores text.
    usable_ids = {str(point.id) for point in usable_points}
    ranked_points.extend(
        point for point in points if str(point.id) not in usable_ids
    )
    return ranked_points, scores_by_id


async def rerank_chunks(
    query: str,
    points: Sequence[Any],
    *,
    model_name: str = "cross-encoder/ms-marco-MiniLM-L6-v2",
) -> tuple[list[Any], dict[str, float]]:
    """Rerank Qdrant candidates; gracefully fall back to vector-score order.

    The model is downloaded from Hugging Face on first use and runs locally on
    CPU. No external reranking API or paid service is used.
    """
    if len(points) < 2:
        return list(points), {}

    try:
        return await asyncio.to_thread(_rerank_sync, query, points, model_name)
    except Exception:
        logger.exception(
            "Cross-encoder reranking failed; falling back to Qdrant similarity order"
        )
        fallback = sorted(
            points,
            key=lambda point: (
                float(point.score)
                if getattr(point, "score", None) is not None
                else float("-inf")
            ),
            reverse=True,
        )
        return fallback, {}
