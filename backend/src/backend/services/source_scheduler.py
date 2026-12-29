import logging
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.models.ingestion_job import IngestionJob, IngestionJobStatus, IngestionJobType
from backend.models.source import Source
from backend.services.ingestion_events import publish_jobs_available

logger = logging.getLogger(__name__)


async def enqueue_due_source_sync_jobs(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    redis_client=None,
    batch_size: int = 25,
) -> int:
    """Enqueue due source syncs in PostgreSQL and publish one wake-up signal.

    Source rows are locked with SKIP LOCKED. Manual source-job creation takes
    the same row lock, preventing overlapping SOURCE jobs across schedulers and
    API workers without introducing another broker or queue.
    """
    if batch_size <= 0:
        raise ValueError("batch_size must be greater than zero.")

    now = datetime.now(timezone.utc)
    active_source_job = (
        select(IngestionJob.id)
        .where(
            IngestionJob.source_id == Source.id,
            IngestionJob.job_type == IngestionJobType.SOURCE.value,
            IngestionJob.status.in_([
                IngestionJobStatus.PENDING.value,
                IngestionJobStatus.RUNNING.value,
            ]),
        )
        .exists()
    )

    enqueued = 0
    async with session_factory() as session:
        result = await session.execute(
            select(Source)
            .where(
                Source.is_active.is_(True),
                Source.next_sync_at <= now,
                ~active_source_job,
            )
            .order_by(Source.next_sync_at.asc(), Source.id.asc())
            .limit(batch_size)
            .with_for_update(skip_locked=True)
        )
        due_sources = result.scalars().all()

        for source in due_sources:
            session.add(
                IngestionJob(
                    source_id=source.id,
                    job_type=IngestionJobType.SOURCE.value,
                    status=IngestionJobStatus.PENDING.value,
                )
            )
            enqueued += 1

        # Source-row locks serialize scheduler instances and manual enqueue
        # requests. Commit durable jobs before publishing an ephemeral signal.
        await session.commit()

    if enqueued:
        await publish_jobs_available(
            redis_client,
            job_count=enqueued,
            producer="source-scheduler",
        )
        logger.info("Scheduled %d due source synchronization job(s).", enqueued)
    return enqueued
