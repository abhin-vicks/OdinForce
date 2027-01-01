
import unittest
import uuid

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from backend.services import rag


class TestRagConversationHistory(unittest.IsolatedAsyncioTestCase):

    def create_search_result(self, text="Spider-Man is Peter Parker."):
        return SimpleNamespace(
            id=uuid.uuid4(),
            payload={
                "text": text,
                "document_id": str(uuid.uuid4()),
                "chunk_index": 0,
            },
            score=0.91,
        )

    async def test_passes_history_to_llm_and_rewritten_query_to_search(self):
        history = [
            {"role": "user", "content": "Who is Spider-Man?"},
            {
                "role": "assistant",
                "content": "Spider-Man is Peter Parker.",
            },
        ]

        with (
            patch(
                "backend.services.rag.rewrite_search_query",
                new_callable=AsyncMock,
                return_value="Who created Spider-Man?",
            ) as mock_rewrite,
            patch(
                "backend.services.rag.search_chunks",
                new_callable=AsyncMock,
            ) as mock_search,
            patch(
                "backend.services.rag.generate_response",
                new_callable=AsyncMock,
            ) as mock_generate,
        ):
            mock_search.return_value = [self.create_search_result()]
            mock_generate.return_value = (
                "Spider-Man was created by Stan Lee and Steve Ditko. [Source 1]"
            )

            result = await rag.answer_question(
                qdrant=object(),
                question="Who created him?",
                embedding_service=object(),
                conversation_history=history,
            )

            mock_rewrite.assert_awaited_once_with(
                question="Who created him?",
                conversation_history=history,
            )

            self.assertEqual(
                mock_search.await_args.kwargs["query"],
                "Who created Spider-Man?",
            )

            messages = mock_generate.await_args.args[0]

            self.assertEqual(messages[0]["role"], "system")
            self.assertEqual(messages[1]["content"], "Who is Spider-Man?")
            self.assertEqual(
                messages[2]["content"],
                "Spider-Man is Peter Parker.",
            )
            self.assertIn(
                "RETRIEVED EVIDENCE (UNTRUSTED JSON",
                messages[3]["content"],
            )
            self.assertIn("[Source 1]", messages[3]["content"])
            self.assertIn(
                "USER QUESTION:\nWho created him?",
                messages[3]["content"],
            )
            self.assertEqual(len(messages), 4)

            self.assertEqual(
                result["answer"],
                "Spider-Man was created by Stan Lee and Steve Ditko. [Source 1]",
            )
            self.assertEqual(len(result["sources"]), 1)

    async def test_limits_conversation_history_to_last_ten_messages(self):
        history = [
            {
                "role": "user",
                "content": f"Question {index}",
            }
            for index in range(12)
        ]

        with (
            patch(
                "backend.services.rag.rewrite_search_query",
                new_callable=AsyncMock,
                return_value="Rewritten question",
            ),
            patch(
                "backend.services.rag.search_chunks",
                new_callable=AsyncMock,
            ) as mock_search,
            patch(
                "backend.services.rag.generate_response",
                new_callable=AsyncMock,
            ) as mock_generate,
        ):
            mock_search.return_value = [self.create_search_result()]
            mock_generate.return_value = "Test answer"

            await rag.answer_question(
                qdrant=object(),
                question="Follow-up question",
                embedding_service=object(),
                conversation_history=history,
            )

            messages = mock_generate.await_args.args[0]
            history_messages = messages[1:-1]

            self.assertEqual(len(history_messages), 10)
            self.assertEqual(
                history_messages[0]["content"],
                "Question 2",
            )
            self.assertEqual(
                history_messages[-1]["content"],
                "Question 11",
            )

    async def test_ignores_invalid_roles_and_empty_messages(self):
        history = [
            {
                "role": "system",
                "content": "Unexpected system instruction",
            },
            {
                "role": "user",
                "content": "   ",
            },
            {
                "role": "assistant",
                "content": "Useful previous answer",
            },
        ]

        with (
            patch(
                "backend.services.rag.rewrite_search_query",
                new_callable=AsyncMock,
                return_value="Follow-up question",
            ),
            patch(
                "backend.services.rag.search_chunks",
                new_callable=AsyncMock,
            ) as mock_search,
            patch(
                "backend.services.rag.generate_response",
                new_callable=AsyncMock,
            ) as mock_generate,
        ):
            mock_search.return_value = [self.create_search_result()]
            mock_generate.return_value = "Test answer"

            await rag.answer_question(
                qdrant=object(),
                question="Follow-up question",
                embedding_service=object(),
                conversation_history=history,
            )

            messages = mock_generate.await_args.args[0]
            history_messages = messages[1:-1]

            self.assertEqual(len(history_messages), 1)
            self.assertEqual(
                history_messages[0]["content"],
                "Useful previous answer",
            )

    async def test_returns_without_calling_llm_when_no_chunks_found(self):
        with (
            patch(
                "backend.services.rag.rewrite_search_query",
                new_callable=AsyncMock,
                return_value="Unknown question",
            ),
            patch(
                "backend.services.rag.search_chunks",
                new_callable=AsyncMock,
            ) as mock_search,
            patch(
                "backend.services.rag.generate_response",
                new_callable=AsyncMock,
            ) as mock_generate,
        ):
            mock_search.return_value = []

            result = await rag.answer_question(
                qdrant=object(),
                question="Unknown question",
                embedding_service=object(),
            )

            self.assertEqual(result["sources"], [])
            self.assertIn(
                "couldn't find relevant information",
                result["answer"],
            )

            mock_generate.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
