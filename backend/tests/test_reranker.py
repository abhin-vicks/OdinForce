import unittest
from types import SimpleNamespace
from unittest.mock import patch

from backend.services.reranker import _rerank_sync, rerank_chunks


def point(point_id: str, text: str, score: float):
    return SimpleNamespace(
        id=point_id,
        payload={"text": text},
        score=score,
    )


class FakeCrossEncoder:
    def predict(self, pairs, *, batch_size, show_progress_bar):
        assert batch_size == 16
        assert show_progress_bar is False
        return [0.2, 0.9, 0.5][: len(pairs)]


class TestReranker(unittest.IsolatedAsyncioTestCase):
    def test_rerank_sync_uses_cross_encoder_scores_not_vector_scores(self):
        candidates = [
            point("a", "low relevance passage", 0.99),
            point("b", "high relevance passage", 0.70),
            point("c", "medium relevance passage", 0.80),
        ]
        fake_encoder = FakeCrossEncoder()

        with patch(
            "backend.services.reranker._load_cross_encoder",
            return_value=fake_encoder,
        ):
            ranked, scores = _rerank_sync("question", candidates, "test-model")

        self.assertEqual([item.id for item in ranked], ["b", "c", "a"])
        self.assertEqual(scores, {"b": 0.9, "c": 0.5, "a": 0.2})

    async def test_rerank_chunks_falls_back_to_vector_order_on_model_error(self):
        candidates = [
            point("low", "less similar", 0.4),
            point("high", "more similar", 0.8),
        ]
        with patch(
            "backend.services.reranker._rerank_sync",
            side_effect=RuntimeError("model download failed"),
        ):
            ranked, scores = await rerank_chunks(
                "question", candidates, model_name="broken"
            )

        self.assertEqual([item.id for item in ranked], ["high", "low"])
        self.assertEqual(scores, {})

    async def test_skips_model_for_zero_or_one_candidate(self):
        only_candidate = point("one", "one passage", 0.8)
        with patch("backend.services.reranker._rerank_sync") as run_reranker:
            ranked, scores = await rerank_chunks("question", [only_candidate])

        self.assertEqual(ranked, [only_candidate])
        self.assertEqual(scores, {})
        run_reranker.assert_not_called()
