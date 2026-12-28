from __future__ import annotations

import json
import logging

from redis.exceptions import RedisError

from backend.config import get_settings

logger = logging.getLogger(__name__)


async def publish_jobs_available(
    redis_client,
    *,
    job_count: int,
    producer: str,
) -> bool:
    """Best-effort wake-up signal after jobs have committed to PostgreSQL.

    PostgreSQL remains the durable queue. A Redis publish failure must never
    roll back or misreport already-committed jobs; workers recover them through
    their periodic PostgreSQL fallback poll.
    """
    if redis_client is None or job_count <= 0:
        return False

    payload = json.dumps(
        {
            "event": "jobs_available",
            "count": job_count,
            "producer": producer,
        },
        separators=(",", ":"),
    )

    try:
        await redis_client.publish(get_settings().INGESTION_JOBS_CHANNEL, payload)
    except (RedisError, OSError, TimeoutError):
        logger.warning(
            "Could not publish ingestion wake-up signal; committed jobs "
            "will be recovered by worker polling: producer=%s jobs=%d",
            producer,
            job_count,
            exc_info=True,
        )
        return False

    logger.debug(
        "Published ingestion wake-up signal: producer=%s jobs=%d",
        producer,
        job_count,
    )
    return True
