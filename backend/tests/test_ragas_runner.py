import asyncio
import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import patch

from backend.evaluation.ragas_runner import score_ragas_case


class FakeMetric:
    def __init__(self, name, tracker):
        self.name = name
        self.tracker = tracker

    async def ascore(self, **kwargs):
        self.tracker["active"] += 1
        self.tracker["max_active"] = max(
            self.tracker["max_active"],
            self.tracker["active"],
        )
        self.tracker["calls"].append(self.name)

        try:
            await asyncio.sleep(0.02)
            return SimpleNamespace(value=0.75, reason=None)
        finally:
            self.tracker["active"] -= 1


class TestRagasRunner(unittest.IsolatedAsyncioTestCase):
    def make_metrics(self, tracker):
        names = [
            "faithfulness",
            "answer_relevancy",
            "context_precision",
            "context_recall",
            "factual_correctness",
        ]
        return [(name, FakeMetric(name, tracker)) for name in names]

    async def test_invalid_answer_skips_answer_metrics_but_scores_context(self):
        tracker = {"active": 0, "max_active": 0, "calls": []}

        with patch(
            "backend.evaluation.ragas_runner.observation",
            side_effect=lambda **kwargs: nullcontext(None),
        ):
            results = await score_ragas_case(
                question="Who is Spider-Man?",
                answer="Citation fallback",
                contexts=["Spider-Man is Peter Parker."],
                reference="Spider-Man is Peter Parker.",
                metrics=self.make_metrics(tracker),
                answer_valid=False,
                max_concurrency=2,
            )

        for name in (
            "faithfulness",
            "answer_relevancy",
            "factual_correctness",
        ):
            self.assertEqual(results[name]["status"], "skipped")

        self.assertEqual(results["context_precision"]["status"], "scored")
        self.assertEqual(results["context_recall"]["status"], "scored")
        self.assertEqual(
            set(tracker["calls"]),
            {"context_precision", "context_recall"},
        )

    async def test_metric_execution_obeys_concurrency_limit(self):
        tracker = {"active": 0, "max_active": 0, "calls": []}

        with patch(
            "backend.evaluation.ragas_runner.observation",
            side_effect=lambda **kwargs: nullcontext(None),
        ):
            results = await score_ragas_case(
                question="Who is Spider-Man?",
                answer="Peter Parker is Spider-Man [Source 1].",
                contexts=["Spider-Man is Peter Parker."],
                reference="Peter Parker is Spider-Man.",
                metrics=self.make_metrics(tracker),
                answer_valid=True,
                max_concurrency=2,
            )

        self.assertEqual(len(results), 5)
        self.assertEqual(tracker["max_active"], 2)
        self.assertTrue(
            all(item["status"] == "scored" for item in results.values())
        )


if __name__ == "__main__":
    unittest.main()
