
import unittest
import uuid

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from backend.services import rag


class TestRagConversationHistory(unittest.IsolatedAsyncioTestCase):

    def setUp(self):
        # These tests isolate conversation handling from the new retrieval stages.
        self.expansion_patcher = patch(
            "backend.services.rag.expand_search_queries",
            new_callable=AsyncMock,
            side_effect=lambda query, **kwargs: [query],
        )
        self.rerank_patcher = patch(
            "backend.services.rag.rerank_chunks",
            new_callable=AsyncMock,
            side_effect=lambda query, points, **kwargs: (points, {}),
        )
        self.expansion_patcher.start()
        self.rerank_patcher.start()
        self.addCleanup(self.expansion_patcher.stop)
        self.addCleanup(self.rerank_patcher.stop)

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



    async def test_expanded_searches_are_deduplicated_and_reranked_before_generation(self):
        first = self.create_search_result("First candidate passage.")
        duplicate = self.create_search_result("Duplicate candidate passage.")
        third = self.create_search_result("Third candidate passage.")
        fourth = self.create_search_result("Fourth candidate passage.")
        scores = {str(third.id): 0.95, str(first.id): 0.82}
        test_settings = SimpleNamespace(
            RAG_BLOCK_PROMPT_INJECTION=True,
            RAG_REQUIRE_CITATIONS=True,
            RAG_QUERY_EXPANSION_ENABLED=True,
            RAG_QUERY_EXPANSION_COUNT=2,
            RAG_RERANKER_ENABLED=True,
            RAG_RERANKER_MODEL="test-cross-encoder",
            RAG_RERANK_CANDIDATE_MULTIPLIER=3,
        )

        with (
            patch("backend.services.rag.get_settings", return_value=test_settings),
            patch(
                "backend.services.rag.rewrite_search_query",
                new_callable=AsyncMock,
                return_value="standalone question",
            ),
            patch(
                "backend.services.rag.expand_search_queries",
                new_callable=AsyncMock,
                return_value=["standalone question", "alternative one", "alternative two"],
            ) as mock_expand,
            patch(
                "backend.services.rag.search_chunks",
                new_callable=AsyncMock,
                side_effect=[[first, duplicate], [duplicate, third], [fourth]],
            ) as mock_search,
            patch(
                "backend.services.rag.rerank_chunks",
                new_callable=AsyncMock,
                return_value=([third, first], scores),
            ) as mock_rerank,
            patch(
                "backend.services.rag.generate_response",
                new_callable=AsyncMock,
                return_value="Third fact [Source 1]. First fact [Source 2].",
            ),
        ):
            result = await rag.answer_question(
                qdrant=object(),
                question="User question",
                embedding_service=object(),
                retrieval_limit=5,
            )

        mock_expand.assert_awaited_once()
        assert mock_search.await_count == 3
        assert [call.kwargs["query"] for call in mock_search.await_args_list] == [
            "standalone question",
            "alternative one",
            "alternative two",
        ]
        assert all(call.kwargs["limit"] == 15 for call in mock_search.await_args_list)
        mock_rerank.assert_awaited_once()
        rerank_query, rerank_candidates = mock_rerank.await_args.args[:2]
        assert rerank_query == "standalone question"
        assert {str(point.id) for point in rerank_candidates} == {
            str(first.id), str(duplicate.id), str(third.id), str(fourth.id)
        }
        assert [source["chunk_id"] for source in result["sources"]] == [
            str(third.id), str(first.id)
        ]
        assert result["sources"][0]["rerank_score"] == 0.95
        assert result["sources"][1]["rerank_score"] == 0.82

if __name__ == "__main__":
    unittest.main()
