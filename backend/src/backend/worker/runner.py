from __future__ import annotations

import asyncio
import logging
from contextlib import suppress

from qdrant_client import AsyncQdrantClient
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.config import Settings, get_settings
from backend.ingestion.embeddings import EmbeddingService
from backend.services.ingestion_events import publish_jobs_available
from backend.services.source_scheduler import enqueue_due_source_sync_jobs
from backend.worker.jobs import claim_next_job, recover_stale_jobs
from backend.worker.processor import process_job

logger = logging.getLogger(__name__)


async def claim_job(
    session_factory: async_sessionmaker[AsyncSession],
):
    """Atomically claim one durable PostgreSQL job."""
    async with session_factory() as session:
        job = await claim_next_job(session)
        if job is None:
            return None
        await session.commit()
        return job.id


async def recover_jobs(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    stale_threshold_seconds: int | None = None,
    redis_client=None,
) -> int:
    async with session_factory() as session:
        if stale_threshold_seconds is None:
            recovered_count = await recover_stale_jobs(session)
        else:
            recovered_count = await recover_stale_jobs(
                session,
                stale_threshold_seconds=stale_threshold_seconds,
            )
        await session.commit()

    if recovered_count:
        logger.warning("Recovered %s stale ingestion jobs.", recovered_count)
        await publish_jobs_available(
            redis_client,
            job_count=recovered_count,
            producer="stale-job-recovery",
        )
    return recovered_count


async def drain_pending_jobs(
    session_factory: async_sessionmaker[AsyncSession],
    qdrant: AsyncQdrantClient,
    embedding_service: EmbeddingService,
    *,
    redis_client=None,
    settings: Settings | None = None,
) -> int:
    """Claim and process currently pending jobs until PostgreSQL is empty."""
    settings = settings or get_settings()
    processed_count = 0

    while True:
        job_id = await claim_job(session_factory)
        if job_id is None:
            return processed_count

        logger.info("Claimed ingestion job: %s", job_id)
        await process_job(
            job_id=job_id,
            session_factory=session_factory,
            qdrant=qdrant,
            embedding_service=embedding_service,
            redis_client=redis_client,
            settings=settings,
        )
        processed_count += 1


async def _source_scheduler_loop(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    redis_client=None,
) -> None:
    """Periodically enqueue due sources into the durable PostgreSQL queue."""
    while True:
        try:
            count = await enqueue_due_source_sync_jobs(
                session_factory,
                redis_client=redis_client,
                batch_size=settings.WORKER_SOURCE_SCHEDULER_BATCH_SIZE,
            )
            if count:
                logger.info("Source scheduler enqueued %d job(s).", count)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Source scheduling pass failed; it will retry.")
        await asyncio.sleep(settings.WORKER_SOURCE_SCHEDULER_INTERVAL_SECONDS)


async def _stale_recovery_loop(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    redis_client=None,
) -> None:
    """Run stale-job maintenance independently of job processing/wake-ups."""
    while True:
        await asyncio.sleep(settings.WORKER_RECOVERY_INTERVAL_SECONDS)
        try:
            await recover_jobs(
                session_factory,
                stale_threshold_seconds=settings.WORKER_STALE_JOB_THRESHOLD_SECONDS,
                redis_client=redis_client,
            )
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Periodic stale-job recovery failed; it will retry.")


async def _close_pubsub(pubsub) -> None:
    if pubsub is None:
        return
    try:
        await pubsub.aclose()
    except (RedisError, OSError, TimeoutError):
        logger.debug("Error while closing Redis Pub/Sub connection.", exc_info=True)


async def _subscribe_to_jobs(redis_client, channel: str):
    """Return a subscribed Pub/Sub connection, or None when Redis is offline."""
    if redis_client is None:
        return None

    pubsub = None
    try:
        pubsub = redis_client.pubsub()
        await pubsub.subscribe(channel)
    except (RedisError, OSError, TimeoutError):
        logger.warning(
            "Redis Pub/Sub subscription unavailable; worker will use "
            "PostgreSQL fallback polling.",
            exc_info=True,
        )
        await _close_pubsub(pubsub)
        return None

    logger.info("Subscribed to ingestion notifications: channel=%s", channel)
    return pubsub


async def run_worker(
    session_factory: async_sessionmaker[AsyncSession],
    qdrant: AsyncQdrantClient,
    embedding_service: EmbeddingService,
    *,
    redis_client=None,
    settings: Settings | None = None,
) -> None:
    """Run a PostgreSQL-backed worker with Redis Pub/Sub as a wake-up hint.

    Startup drain and periodic PostgreSQL polling are mandatory because Redis
    Pub/Sub messages are ephemeral and can be missed while a worker is offline.
    """
    settings = settings or get_settings()
    loop = asyncio.get_running_loop()
    poll_interval = settings.WORKER_POLL_INTERVAL_SECONDS
    reconnect_interval = settings.WORKER_REDIS_RECONNECT_INTERVAL_SECONDS
    channel = settings.INGESTION_JOBS_CHANNEL

    logger.info(
        "OdinForce worker started: poll_interval=%ss recovery_interval=%ss",
        poll_interval,
        settings.WORKER_RECOVERY_INTERVAL_SECONDS,
    )

    # Recover jobs abandoned by a previous worker before starting normal work.
    await recover_jobs(
        session_factory,
        stale_threshold_seconds=settings.WORKER_STALE_JOB_THRESHOLD_SECONDS,
        redis_client=redis_client,
    )
    maintenance_task = asyncio.create_task(
        _stale_recovery_loop(session_factory, settings, redis_client),
        name="odinforce-stale-job-recovery",
    )
    source_scheduler_task = asyncio.create_task(
        _source_scheduler_loop(session_factory, settings, redis_client),
        name="odinforce-source-scheduler",
    )

    # Subscribe before the first drain to close the startup race: notifications
    # published after subscription are buffered while the initial DB drain runs.
    pubsub = None
    next_reconnect_at = loop.time() + reconnect_interval
    next_poll_at = 0.0  # Immediate startup drain.

    try:
        pubsub = await _subscribe_to_jobs(redis_client, channel)
        while True:
            now = loop.time()
            if now >= next_poll_at:
                try:
                    count = await drain_pending_jobs(
                        session_factory,
                        qdrant,
                        embedding_service,
                        redis_client=redis_client,
                        settings=settings,
                    )
                    if count:
                        logger.info("Drained %d ingestion job(s).", count)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.exception("Unexpected error while draining ingestion jobs.")
                # Always retain a bounded fallback poll, regardless of Redis state.
                next_poll_at = loop.time() + poll_interval

            now = loop.time()
            if pubsub is None and redis_client is not None and now >= next_reconnect_at:
                pubsub = await _subscribe_to_jobs(redis_client, channel)
                next_reconnect_at = loop.time() + reconnect_interval

            wait_seconds = max(0.1, next_poll_at - loop.time())
            if pubsub is not None:
                try:
                    message = await pubsub.get_message(
                        ignore_subscribe_messages=True,
                        timeout=wait_seconds,
                    )
                except asyncio.CancelledError:
                    raise
                except (RedisError, OSError, TimeoutError):
                    logger.warning(
                        "Redis Pub/Sub connection lost; falling back to PostgreSQL polling.",
                        exc_info=True,
                    )
                    await _close_pubsub(pubsub)
                    pubsub = None
                    next_reconnect_at = loop.time() + reconnect_interval
                else:
                    if message is not None:
                        logger.debug("Received ingestion wake-up notification.")
                        next_poll_at = 0.0
            else:
                # If Redis is unavailable, sleep until the next DB poll or the
                # next reconnect attempt, whichever comes first.
                until_poll = max(0.1, next_poll_at - loop.time())
                if redis_client is not None:
                    until_reconnect = max(0.1, next_reconnect_at - loop.time())
                    await asyncio.sleep(min(until_poll, until_reconnect))
                else:
                    await asyncio.sleep(until_poll)

    except asyncio.CancelledError:
        logger.info("Worker shutdown requested.")
        raise
    finally:
        maintenance_task.cancel()
        source_scheduler_task.cancel()
        with suppress(asyncio.CancelledError):
            await maintenance_task
        with suppress(asyncio.CancelledError):
            await source_scheduler_task
        await _close_pubsub(pubsub)
