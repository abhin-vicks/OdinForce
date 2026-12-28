from __future__ import annotations

import logging
import secrets
from contextlib import asynccontextmanager

from fastapi import HTTPException, status
from redis.exceptions import RedisError

logger = logging.getLogger(__name__)


_ACQUIRE_SCRIPT = """
local time = redis.call('TIME')
local now_ms = (tonumber(time[1]) * 1000) + math.floor(tonumber(time[2]) / 1000)
local lease_ms = tonumber(ARGV[1])
local global_limit = tonumber(ARGV[2])
local tier_limit = tonumber(ARGV[3])
local token = ARGV[4]

for i = 1, 2 do
    redis.call('ZREMRANGEBYSCORE', KEYS[i], '-inf', now_ms)
end

local global_count = redis.call('ZCARD', KEYS[1])
local tier_count = redis.call('ZCARD', KEYS[2])
local retry_at = now_ms

if global_count >= global_limit then
    local oldest = redis.call('ZRANGE', KEYS[1], 0, 0, 'WITHSCORES')
    if oldest[2] then retry_at = math.max(retry_at, tonumber(oldest[2])) end
end
if tier_count >= tier_limit then
    local oldest = redis.call('ZRANGE', KEYS[2], 0, 0, 'WITHSCORES')
    if oldest[2] then retry_at = math.max(retry_at, tonumber(oldest[2])) end
end

if retry_at > now_ms then
    return {0, math.max(1, math.ceil((retry_at - now_ms) / 1000))}
end

local expires_at = now_ms + lease_ms
redis.call('ZADD', KEYS[1], expires_at, token)
redis.call('ZADD', KEYS[2], expires_at, token)
redis.call('PEXPIRE', KEYS[1], lease_ms + 5000)
redis.call('PEXPIRE', KEYS[2], lease_ms + 5000)
return {1, 0}
"""

_RELEASE_SCRIPT = """
redis.call('ZREM', KEYS[1], ARGV[1])
redis.call('ZREM', KEYS[2], ARGV[1])
if redis.call('ZCARD', KEYS[1]) == 0 then redis.call('DEL', KEYS[1]) end
if redis.call('ZCARD', KEYS[2]) == 0 then redis.call('DEL', KEYS[2]) end
return 1
"""


@asynccontextmanager
async def inference_slot(redis_client, settings, tier: str):
    """Acquire a Redis-backed global and guest/account inference lease.

    PostgreSQL, local asyncio semaphores, and per-process locks are deliberately
    not involved: every API worker competes for the same Redis leases.
    """
    if tier not in {"guest", "account"}:
        raise ValueError("Inference tier must be 'guest' or 'account'.")

    namespace = f"odinforce:{settings.ENVIRONMENT.lower()}:llm:active"
    global_key = f"{namespace}:global"
    tier_key = f"{namespace}:{tier}"
    token = secrets.token_urlsafe(24)

    # A lease must outlive the configured LiteLLM timeout/retry budget. If a
    # process dies, Redis removes its slot after this bounded period.
    timeout_budget = settings.LLM_TIMEOUT_SECONDS * (settings.LLM_NUM_RETRIES + 1)
    lease_seconds = max(
        settings.LLM_CONCURRENCY_LEASE_SECONDS,
        int(timeout_budget) + 30,
    )
    global_limit = settings.LLM_CONCURRENCY_GLOBAL
    tier_limit = (
        settings.LLM_CONCURRENCY_GUEST
        if tier == "guest"
        else settings.LLM_CONCURRENCY_ACCOUNT
    )

    try:
        acquired, retry_after = await redis_client.eval(
            _ACQUIRE_SCRIPT,
            2,
            global_key,
            tier_key,
            lease_seconds * 1000,
            global_limit,
            tier_limit,
            token,
        )
    except (RedisError, OSError, TimeoutError) as exc:
        logger.error("Redis inference-slot acquisition failed: tier=%s", tier)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI capacity protection is temporarily unavailable. Please try again.",
        ) from exc

    if not int(acquired):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="OdinForce is handling its current AI request capacity. Please retry shortly.",
            headers={"Retry-After": str(max(1, int(retry_after)))},
        )

    try:
        yield
    finally:
        try:
            await redis_client.eval(
                _RELEASE_SCRIPT,
                2,
                global_key,
                tier_key,
                token,
            )
        except (RedisError, OSError, TimeoutError):
            # The lease expires automatically if a release cannot reach Redis.
            logger.exception("Could not release Redis inference slot: tier=%s", tier)
