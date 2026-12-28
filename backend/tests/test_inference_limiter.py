import asyncio
import unittest
from types import SimpleNamespace

import fakeredis
from fastapi import HTTPException

from backend.services.inference_limiter import inference_slot


class TestDistributedInferenceLimiter(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.server = fakeredis.FakeServer()
        self.redis_a = fakeredis.FakeAsyncRedis(
            server=self.server,
            decode_responses=True,
        )
        self.redis_b = fakeredis.FakeAsyncRedis(
            server=self.server,
            decode_responses=True,
        )
        self.settings = SimpleNamespace(
            ENVIRONMENT="test",
            LLM_TIMEOUT_SECONDS=120.0,
            LLM_NUM_RETRIES=2,
            LLM_CONCURRENCY_LEASE_SECONDS=420,
            LLM_CONCURRENCY_GLOBAL=2,
            LLM_CONCURRENCY_GUEST=1,
            LLM_CONCURRENCY_ACCOUNT=2,
        )

    async def asyncTearDown(self):
        await self.redis_a.aclose()
        await self.redis_b.aclose()

    async def test_guest_limit_is_shared_between_api_workers(self):
        entered = asyncio.Event()
        release = asyncio.Event()

        async def first_request():
            async with inference_slot(self.redis_a, self.settings, "guest"):
                entered.set()
                await release.wait()

        task = asyncio.create_task(first_request())
        await entered.wait()
        try:
            with self.assertRaises(HTTPException) as context:
                async with inference_slot(self.redis_b, self.settings, "guest"):
                    self.fail("A second guest request should not acquire a slot")
            self.assertEqual(context.exception.status_code, 429)
            self.assertIn("Retry-After", context.exception.headers)
        finally:
            release.set()
            await task

        # The first request released the shared lease, so another worker can acquire it.
        async with inference_slot(self.redis_b, self.settings, "guest"):
            pass

    async def test_global_limit_applies_across_guest_and_account_tiers(self):
        guest_entered = asyncio.Event()
        account_entered = asyncio.Event()
        release = asyncio.Event()

        async def hold(redis_client, tier, entered):
            async with inference_slot(redis_client, self.settings, tier):
                entered.set()
                await release.wait()

        guest_task = asyncio.create_task(hold(self.redis_a, "guest", guest_entered))
        account_task = asyncio.create_task(hold(self.redis_b, "account", account_entered))
        await asyncio.gather(guest_entered.wait(), account_entered.wait())
        try:
            with self.assertRaises(HTTPException) as context:
                async with inference_slot(self.redis_a, self.settings, "account"):
                    self.fail("The global concurrency limit should be full")
            self.assertEqual(context.exception.status_code, 429)
        finally:
            release.set()
            await asyncio.gather(guest_task, account_task)

    async def test_redis_failure_prevents_unprotected_inference(self):
        class BrokenRedis:
            async def eval(self, *_args, **_kwargs):
                raise ConnectionError("Redis unavailable")

        with self.assertRaises(HTTPException) as context:
            async with inference_slot(BrokenRedis(), self.settings, "account"):
                self.fail("Inference must not proceed without its distributed slot")
        self.assertEqual(context.exception.status_code, 503)


if __name__ == "__main__":
    unittest.main()
