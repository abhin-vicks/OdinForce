
import unittest
from unittest.mock import AsyncMock, patch

from backend.services.query_rewriter import rewrite_search_query


class TestQueryRewriter(unittest.IsolatedAsyncioTestCase):

    async def test_returns_original_question_without_history(self):
        with patch(
            "backend.services.query_rewriter.generate_response",
            new_callable=AsyncMock,
        ) as mock_generate:
            result = await rewrite_search_query(
                question="Who is Spider-Man?",
                conversation_history=None,
            )

            self.assertEqual(result, "Who is Spider-Man?")
            mock_generate.assert_not_awaited()

    async def test_rewrites_follow_up_question(self):
        history = [
            {"role": "user", "content": "Who is Spider-Man?"},
            {
                "role": "assistant",
                "content": "Spider-Man is Peter Parker.",
            },
        ]

        with patch(
            "backend.services.query_rewriter.generate_response",
            new_callable=AsyncMock,
        ) as mock_generate:
            mock_generate.return_value = "Who created Spider-Man?"

            result = await rewrite_search_query(
                question="Who created him?",
                conversation_history=history,
            )

            self.assertEqual(result, "Who created Spider-Man?")
            mock_generate.assert_awaited_once()

            self.assertEqual(
                mock_generate.await_args.kwargs["profile"],
                "query_rewrite",
            )

            messages = mock_generate.await_args.args[0]

            self.assertIn("Who is Spider-Man?", messages[1]["content"])
            self.assertIn("Who created him?", messages[1]["content"])

    async def test_uses_only_last_six_history_messages(self):
        history = [
            {
                "role": "user",
                "content": f"Question {index}",
            }
            for index in range(8)
        ]

        with patch(
            "backend.services.query_rewriter.generate_response",
            new_callable=AsyncMock,
        ) as mock_generate:
            mock_generate.return_value = "Rewritten question"

            await rewrite_search_query(
                question="Follow-up question",
                conversation_history=history,
            )

            prompt = mock_generate.await_args.args[0][1]["content"]

            self.assertNotIn("Question 0", prompt)
            self.assertNotIn("Question 1", prompt)
            self.assertIn("Question 2", prompt)
            self.assertIn("Question 7", prompt)

    async def test_falls_back_to_original_question_on_llm_error(self):
        with patch(
            "backend.services.query_rewriter.generate_response",
            new_callable=AsyncMock,
            side_effect=RuntimeError("LLM unavailable"),
        ):
            result = await rewrite_search_query(
                question="Who created him?",
                conversation_history=[
                    {
                        "role": "user",
                        "content": "Who is Spider-Man?",
                    }
                ],
            )

            self.assertEqual(result, "Who created him?")

    async def test_falls_back_when_llm_returns_empty_response(self):
        with patch(
            "backend.services.query_rewriter.generate_response",
            new_callable=AsyncMock,
            return_value="   ",
        ):
            result = await rewrite_search_query(
                question="Who created him?",
                conversation_history=[
                    {
                        "role": "user",
                        "content": "Who is Spider-Man?",
                    }
                ],
            )

            self.assertEqual(result, "Who created him?")

    async def test_removes_surrounding_quotes_from_rewritten_query(self):
        with patch(
            "backend.services.query_rewriter.generate_response",
            new_callable=AsyncMock,
            return_value='"Who created Spider-Man?"',
        ):
            result = await rewrite_search_query(
                question="Who created him?",
                conversation_history=[
                    {
                        "role": "user",
                        "content": "Who is Spider-Man?",
                    }
                ],
            )

            self.assertEqual(result, "Who created Spider-Man?")

    async def test_returns_original_question_when_history_has_no_valid_messages(self):
        history = [
            {
                "role": "system",
                "content": "Invalid history message",
            },
            {
                "role": "user",
                "content": "   ",
            },
        ]

        with patch(
            "backend.services.query_rewriter.generate_response",
            new_callable=AsyncMock,
        ) as mock_generate:
            result = await rewrite_search_query(
                question="Who created him?",
                conversation_history=history,
            )

            self.assertEqual(result, "Who created him?")
            mock_generate.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
