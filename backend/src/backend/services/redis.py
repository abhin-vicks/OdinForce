from __future__ import annotations

from redis.asyncio import Redis


def create_redis_client(settings) -> Redis:
    """Create the process-shared Redis client used by API services."""
    return Redis(
        host=settings.REDIS_HOST,
        port=settings.REDIS_PORT,
        db=settings.REDIS_DB,
        password=settings.REDIS_PASSWORD,
        decode_responses=True,
        socket_connect_timeout=settings.REDIS_SOCKET_TIMEOUT_SECONDS,
        socket_timeout=settings.REDIS_SOCKET_TIMEOUT_SECONDS,
        health_check_interval=30,
        client_name=f"odinforce-api-{settings.ENVIRONMENT}",
    )


async def check_redis_connection(client: Redis) -> bool:
    await client.ping()
    return True
