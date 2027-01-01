import unittest
from unittest.mock import AsyncMock, patch

from backend.services.query_expander import expand_search_queries


class TestQueryExpander(unittest.IsolatedAsyncioTestCase):
    async def test_returns_original_plus_distinct_alternatives(self):
        with patch(
            "backend.services.query_expander.generate_response",
            new_callable=AsyncMock,
            return_value=(
                "1. Spider-Man's origin and creation\n"
                "- Peter Parker origin story and creators\n"
                "Spider-Man's origin and creation"
            ),
        ) as generate:
            result = await expand_search_queries("Spider-Man origin", expansion_count=2)

        self.assertEqual(
            result,
            [
                "Spider-Man origin",
                "Spider-Man's origin and creation",
                "Peter Parker origin story and creators",
            ],
        )
        generate.assert_awaited_once()
        self.assertEqual(generate.await_args.kwargs["profile"], "query_rewrite")

    async def test_falls_back_to_original_query_when_generation_fails(self):
        with patch(
            "backend.services.query_expander.generate_response",
            new_callable=AsyncMock,
            side_effect=RuntimeError("Gemini unavailable"),
        ):
            result = await expand_search_queries("Batman history")

        self.assertEqual(result, ["Batman history"])

    async def test_returns_original_when_expansion_is_disabled(self):
        with patch(
            "backend.services.query_expander.generate_response",
            new_callable=AsyncMock,
        ) as generate:
            result = await expand_search_queries("Batman history", expansion_count=0)

        self.assertEqual(result, ["Batman history"])
        generate.assert_not_awaited()

    async def test_rejects_short_and_overlong_alternatives(self):
        long_query = "x" * 201
        with patch(
            "backend.services.query_expander.generate_response",
            new_callable=AsyncMock,
            return_value=f"A\n{long_query}\nBatman comic book history",
        ):
            result = await expand_search_queries("Batman history")

        self.assertEqual(result, ["Batman history", "Batman comic book history"])
