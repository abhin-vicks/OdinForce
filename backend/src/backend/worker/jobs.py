from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.ingestion_job import IngestionJob, IngestionJobStatus
from backend.models.source import Source
from backend.services.ingestion_jobs import transition_ingestion_job

STALE_JOB_THRESHOLD_SECONDS = 120
MAX_ATTEMPTS = 3


async def claim_next_job(session: AsyncSession) -> IngestionJob | None:
    statement = (
        select(IngestionJob)
        .join(Source, Source.id == IngestionJob.source_id)
        .where(
            IngestionJob.status == IngestionJobStatus.PENDING.value,
            Source.is_active.is_(True),
        )
        .order_by(IngestionJob.created_at.asc())
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    result = await session.execute(statement)
    job = result.scalar_one_or_none()
    if job is None:
        return None
    transition_ingestion_job(job, IngestionJobStatus.RUNNING)
    return job


async def refresh_job_heartbeat(session: AsyncSession, job_id: UUID) -> bool:
    statement = (
        update(IngestionJob)
        .where(
            IngestionJob.id == job_id,
            IngestionJob.status == IngestionJobStatus.RUNNING.value,
        )
        .values(heartbeat_at=datetime.now(timezone.utc))
        .returning(IngestionJob.id)
    )
    result = await session.execute(statement)
    return result.scalar_one_or_none() is not None


async def find_stale_jobs(
    session: AsyncSession,
    *,
    stale_threshold_seconds: int = STALE_JOB_THRESHOLD_SECONDS,
) -> list[IngestionJob]:
    cutoff_time = datetime.now(timezone.utc) - timedelta(
        seconds=stale_threshold_seconds
    )
    statement = (
        select(IngestionJob)
        .where(
            IngestionJob.status == IngestionJobStatus.RUNNING.value,
            or_(
                IngestionJob.heartbeat_at < cutoff_time,
                and_(
                    IngestionJob.heartbeat_at.is_(None),
                    IngestionJob.started_at < cutoff_time,
                ),
            ),
        )
        .order_by(IngestionJob.heartbeat_at.asc())
        .with_for_update(skip_locked=True)
    )
    result = await session.execute(statement)
    return list(result.scalars().all())


async def recover_stale_jobs(
    session: AsyncSession,
    *,
    stale_threshold_seconds: int = STALE_JOB_THRESHOLD_SECONDS,
) -> int:
    stale_jobs = await find_stale_jobs(
        session,
        stale_threshold_seconds=stale_threshold_seconds,
    )
    recovered_count = 0

    for job in stale_jobs:
        if job.attempt_count >= MAX_ATTEMPTS:
            transition_ingestion_job(
                job,
                IngestionJobStatus.FAILED,
                error_message="Worker heartbeat expired. Maximum attempts exhausted.",
            )
        else:
            transition_ingestion_job(
                job,
                IngestionJobStatus.PENDING,
                error_message="Worker heartbeat expired. Job will be retried.",
            )
        recovered_count += 1

    return recovered_count
