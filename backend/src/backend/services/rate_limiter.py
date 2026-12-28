from __future__ import annotations

import hashlib
import hmac
import ipaddress
import logging
from dataclasses import dataclass

from fastapi import HTTPException, Request, status
from redis.exceptions import RedisError

logger = logging.getLogger(__name__)


# A fixed window starts on the first request in that window. INCR and the
# first-request PEXPIRE happen in one Lua execution, so concurrent API workers
# cannot split the increment/expiry operation.
_INCREMENT_AND_EXPIRE_SCRIPT = """
local allowed = 1
local retry_after_ms = 0
for i = 1, #KEYS do
    local limit = tonumber(ARGV[(i - 1) * 2 + 1])
    local window_ms = tonumber(ARGV[(i - 1) * 2 + 2])
    local count = redis.call('INCR', KEYS[i])
    if count == 1 then
        redis.call('PEXPIRE', KEYS[i], window_ms)
    end
    if count > limit then
        allowed = 0
        local ttl = redis.call('PTTL', KEYS[i])
        if ttl > retry_after_ms then
            retry_after_ms = ttl
        end
    end
end
if allowed == 0 then
    return {0, math.max(1, math.ceil(retry_after_ms / 1000))}
end
return {1, 0}
"""


@dataclass(frozen=True)
class RateLimitRule:
    identity_type: str
    identity: str
    limit: int
    window_seconds: int

    def __post_init__(self) -> None:
        if self.limit < 1 or self.window_seconds < 1:
            raise ValueError("Rate-limit values must be positive.")


class RateLimiter:
    def __init__(self, redis_client, hmac_secret: str, environment: str) -> None:
        if len(hmac_secret) < 32:
            raise ValueError("RATE_LIMIT_HMAC_SECRET must contain at least 32 characters.")
        self.redis = redis_client
        self._hmac_secret = hmac_secret.encode("utf-8")
        self._environment = environment.lower()

    def _fingerprint(self, identity_type: str, identity: str) -> str:
        message = f"{identity_type}\0{identity}".encode("utf-8")
        return hmac.new(self._hmac_secret, message, hashlib.sha256).hexdigest()

    def _key(self, scope: str, rule: RateLimitRule) -> str:
        digest = self._fingerprint(rule.identity_type, rule.identity)
        return (
            f"odinforce:{self._environment}:ratelimit:"
            f"{scope}:{rule.identity_type}:{rule.window_seconds}:{digest}"
        )

    async def enforce(self, scope: str, rules: list[RateLimitRule]) -> None:
        if not rules:
            return

        keys = [self._key(scope, rule) for rule in rules]
        arguments: list[int] = []
        for rule in rules:
            arguments.extend((rule.limit, rule.window_seconds * 1000))

        try:
            result = await self.redis.eval(
                _INCREMENT_AND_EXPIRE_SCRIPT,
                len(keys),
                *keys,
                *arguments,
            )
        except (RedisError, OSError, TimeoutError) as exc:
            # Never fall back to process-local counters: they would be bypassed
            # by another Uvicorn worker and would weaken the configured policy.
            logger.error("Redis rate-limit check failed: scope=%s", scope)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Request protection is temporarily unavailable. Please try again.",
            ) from exc

        allowed, retry_after = int(result[0]), int(result[1])
        if not allowed:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests. Please wait before trying again.",
                headers={"Retry-After": str(max(1, retry_after))},
            )


def get_client_ip(request: Request) -> str:
    """Return the ASGI peer address; do not trust arbitrary X-Forwarded-For."""
    client = request.client
    if client is None or not client.host:
        return "unknown"

    host = client.host.strip()
    try:
        return ipaddress.ip_address(host).compressed
    except ValueError:
        # Useful for local TestClient-style hosts. Production deployments should
        # configure Uvicorn's trusted proxy list rather than trusting headers here.
        return host.lower()


async def enforce_guest_session_creation(request: Request) -> None:
    await request.app.state.rate_limiter.enforce(
        "auth:guest-session",
        [RateLimitRule("ip", get_client_ip(request), 20, 10 * 60)],
    )


async def enforce_registration(request: Request) -> None:
    await request.app.state.rate_limiter.enforce(
        "auth:registration",
        [RateLimitRule("ip", get_client_ip(request), 5, 60 * 60)],
    )


async def enforce_login(request: Request, email: str) -> None:
    ip = get_client_ip(request)
    normalized_email = email.strip().casefold()
    await request.app.state.rate_limiter.enforce(
        "auth:login",
        [
            RateLimitRule("ip", ip, 30, 15 * 60),
            RateLimitRule("ip-email", f"{ip}\0{normalized_email}", 5, 15 * 60),
        ],
    )


async def enforce_chat_request(request: Request, principal) -> str:
    ip = get_client_ip(request)
    if principal.is_guest:
        if principal.session_id is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Your guest session is invalid. Refresh the page to continue.",
            )
        tier = "guest"
        rules = [
            RateLimitRule("session", str(principal.session_id), 5, 60),
            RateLimitRule("session", str(principal.session_id), 30, 60 * 60),
            RateLimitRule("ip", ip, 15, 60),
        ]
    else:
        tier = "account"
        rules = [
            RateLimitRule("user", str(principal.user_id), 10, 60),
            RateLimitRule("user", str(principal.user_id), 120, 60 * 60),
            RateLimitRule("ip", ip, 30, 60),
        ]

    await request.app.state.rate_limiter.enforce(f"chat:{tier}", rules)
    return tier
