import unittest
from unittest.mock import AsyncMock, patch

from backend.services import vector_store


class FakeQdrant:
    async def query_points(self, **kwargs):
        self.kwargs = kwargs
        return type("Response", (), {"points": ["point-1"]})()


class FakeEmbeddingService:
    def embed_query(self, query):
        raise AssertionError("Embedding should run through asyncio.to_thread")


class TestEmbeddingOffload(unittest.IsolatedAsyncioTestCase):
    async def test_query_embedding_is_offloaded_from_event_loop(self):
        qdrant = FakeQdrant()
        embedding_service = FakeEmbeddingService()
        with patch(
            "backend.services.vector_store.asyncio.to_thread",
            new_callable=AsyncMock,
            return_value=[0.1, 0.2],
        ) as to_thread:
            points = await vector_store.search_chunks(
                qdrant=qdrant,
                query="Who is Batman?",
                embedding_service=embedding_service,
                limit=4,
            )

        self.assertEqual(points, ["point-1"])
        to_thread.assert_awaited_once()
        bound_method = to_thread.await_args.args[0]
        self.assertIs(bound_method.__self__, embedding_service)
        self.assertIs(bound_method.__func__, FakeEmbeddingService.embed_query)
        self.assertEqual(to_thread.await_args.args[1], "Who is Batman?")
        self.assertEqual(qdrant.kwargs["query"], [0.1, 0.2])
        self.assertEqual(qdrant.kwargs["limit"], 4)


if __name__ == "__main__":
    unittest.main()
