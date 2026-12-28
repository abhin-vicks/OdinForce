import asyncio
import unittest

import fakeredis
from fastapi import HTTPException
from redis.exceptions import ConnectionError as RedisConnectionError

from backend.services.rate_limiter import RateLimitRule, RateLimiter


class TestRedisRateLimiter(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.server = fakeredis.FakeServer()
        self.redis = fakeredis.FakeAsyncRedis(
            server=self.server,
            decode_responses=True,
        )
        self.limiter = RateLimiter(
            redis_client=self.redis,
            hmac_secret="test-rate-limit-hmac-secret-with-at-least-32-chars",
            environment="test",
        )

    async def asyncTearDown(self):
        await self.redis.aclose()

    async def test_rejects_requests_after_fixed_window_limit(self):
        rule = RateLimitRule("ip", "203.0.113.10", 2, 60)
        await self.limiter.enforce("unit", [rule])
        await self.limiter.enforce("unit", [rule])

        with self.assertRaises(HTTPException) as context:
            await self.limiter.enforce("unit", [rule])

        self.assertEqual(context.exception.status_code, 429)
        self.assertGreaterEqual(int(context.exception.headers["Retry-After"]), 1)

    async def test_distinct_windows_use_distinct_atomic_counters(self):
        rules = [
            RateLimitRule("session", "session-123", 5, 60),
            RateLimitRule("session", "session-123", 30, 3600),
        ]
        for _ in range(5):
            await self.limiter.enforce("guest-chat", rules)

        with self.assertRaises(HTTPException) as context:
            await self.limiter.enforce("guest-chat", rules)
        self.assertEqual(context.exception.status_code, 429)

    async def test_window_expires_and_allows_requests_again(self):
        rule = RateLimitRule("ip", "198.51.100.8", 1, 1)
        await self.limiter.enforce("expiry", [rule])
        with self.assertRaises(HTTPException):
            await self.limiter.enforce("expiry", [rule])

        await asyncio.sleep(1.1)
        await self.limiter.enforce("expiry", [rule])

    async def test_multiple_limiter_instances_share_the_same_redis_counters(self):
        second_redis = fakeredis.FakeAsyncRedis(
            server=self.server,
            decode_responses=True,
        )
        second_limiter = RateLimiter(
            second_redis,
            "test-rate-limit-hmac-secret-with-at-least-32-chars",
            "test",
        )
        rule = RateLimitRule("ip", "192.0.2.44", 7, 60)

        outcomes = await asyncio.gather(
            *[
                (self.limiter if index % 2 == 0 else second_limiter).enforce(
                    "shared-workers", [rule]
                )
                for index in range(20)
            ],
            return_exceptions=True,
        )
        allowed = sum(result is None for result in outcomes)
        limited = sum(
            isinstance(result, HTTPException) and result.status_code == 429
            for result in outcomes
        )
        self.assertEqual(allowed, 7)
        self.assertEqual(limited, 13)
        await second_redis.aclose()

    async def test_sensitive_identifiers_are_not_stored_in_redis_keys(self):
        raw_ip = "203.0.113.77"
        raw_email = "private.person@example.com"
        await self.limiter.enforce(
            "login",
            [
                RateLimitRule("ip", raw_ip, 30, 900),
                RateLimitRule("ip-email", f"{raw_ip}\0{raw_email}", 5, 900),
            ],
        )
        keys = [key async for key in self.redis.scan_iter()]
        self.assertTrue(keys)
        self.assertTrue(all(raw_ip not in key for key in keys))
        self.assertTrue(all(raw_email not in key for key in keys))

    async def test_redis_failure_fails_closed_with_service_unavailable(self):
        class BrokenRedis:
            async def eval(self, *_args, **_kwargs):
                raise RedisConnectionError("Redis is unavailable")

        limiter = RateLimiter(
            BrokenRedis(),
            "test-rate-limit-hmac-secret-with-at-least-32-chars",
            "test",
        )
        with self.assertRaises(HTTPException) as context:
            await limiter.enforce(
                "auth-login",
                [RateLimitRule("ip", "203.0.113.1", 30, 900)],
            )
        self.assertEqual(context.exception.status_code, 503)


if __name__ == "__main__":
    unittest.main()
