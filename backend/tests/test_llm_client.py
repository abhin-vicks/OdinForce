
import unittest

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from backend.llm.client import generate_response


class TestLLMClient(unittest.IsolatedAsyncioTestCase):

    def create_settings(self):
        return SimpleNamespace(
            LLM_MODEL="gemini/gemini-3.5-flash-lite",
            LLM_API_KEY="test-api-key",
            LLM_API_BASE=None,
            LLM_MAX_TOKENS=2048,
            LLM_QUERY_REWRITE_MAX_TOKENS=128,
            LLM_TIMEOUT_SECONDS=120.0,
            LLM_NUM_RETRIES=2,
            LLM_COMPLETION_PARAMS={
                "reasoning_effort": "low",
            },
            LLM_QUERY_REWRITE_PARAMS={
                "reasoning_effort": "minimal",
            },
        )

    async def test_uses_configured_model_and_default_parameters(self):
        fake_response = SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content="Test answer")
                )
            ]
        )

        with (
            patch(
                "backend.llm.client.settings",
                self.create_settings(),
            ),
            patch(
                "backend.llm.client.acompletion",
                new_callable=AsyncMock,
            ) as mock_completion,
        ):
            mock_completion.return_value = fake_response

            result = await generate_response([
                {"role": "user", "content": "Hello"},
            ])

            self.assertEqual(result, "Test answer")
            mock_completion.assert_awaited_once()

            params = mock_completion.await_args.kwargs

            self.assertEqual(
                params["model"],
                "gemini/gemini-3.5-flash-lite",
            )
            self.assertEqual(params["api_key"], "test-api-key")
            self.assertEqual(params["reasoning_effort"], "low")
            self.assertEqual(params["max_tokens"], 2048)
            self.assertEqual(params["timeout"], 120.0)

    async def test_query_rewrite_overrides_default_parameters(self):
        fake_response = SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content="Who created Spider-Man?"
                    )
                )
            ]
        )

        with (
            patch(
                "backend.llm.client.settings",
                self.create_settings(),
            ),
            patch(
                "backend.llm.client.acompletion",
                new_callable=AsyncMock,
            ) as mock_completion,
        ):
            mock_completion.return_value = fake_response

            result = await generate_response(
                [{"role": "user", "content": "Who created him?"}],
                profile="query_rewrite",
            )

            self.assertEqual(result, "Who created Spider-Man?")
            mock_completion.assert_awaited_once()

            params = mock_completion.await_args.kwargs

            self.assertEqual(
                params["reasoning_effort"],
                "minimal",
            )
            self.assertEqual(params["max_tokens"], 128)


if __name__ == "__main__":
    unittest.main()
