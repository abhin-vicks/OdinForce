from datetime import datetime, timezone
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.ingestion_job import (
    ACTIVE_PAGE_JOB_INDEX_PREDICATE,
    IngestionJob,
    IngestionJobStatus,
    IngestionJobType,
)
from backend.services.ingestion_events import publish_jobs_available


ALLOWED_TRANSITIONS = {
    IngestionJobStatus.PENDING: {
        IngestionJobStatus.RUNNING,
        IngestionJobStatus.FAILED,
    },
    IngestionJobStatus.RUNNING: {
        IngestionJobStatus.PENDING,
        IngestionJobStatus.COMPLETED,
        IngestionJobStatus.FAILED,
    },
    IngestionJobStatus.COMPLETED: set(),
    IngestionJobStatus.FAILED: set(),
}


def validate_status_transition(
    current_status: str,
    new_status: IngestionJobStatus,
) -> None:
    current = IngestionJobStatus(current_status)
    if new_status not in ALLOWED_TRANSITIONS[current]:
        raise ValueError(
            f"Invalid ingestion job transition: {current.value} -> {new_status.value}"
        )


def transition_ingestion_job(
    job: IngestionJob,
    new_status: IngestionJobStatus,
    error_message: str | None = None,
) -> None:
    validate_status_transition(job.status, new_status)
    now = datetime.now(timezone.utc)

    if new_status == IngestionJobStatus.RUNNING:
        job.attempt_count = (job.attempt_count or 0) + 1
        job.started_at = now
        job.completed_at = None
        job.heartbeat_at = now
        job.error_message = None
    elif new_status == IngestionJobStatus.PENDING:
        job.heartbeat_at = None
        job.error_message = error_message
    elif new_status in {IngestionJobStatus.COMPLETED, IngestionJobStatus.FAILED}:
        job.completed_at = now
        job.heartbeat_at = None
        job.error_message = (
            (error_message or "Ingestion job failed.")
            if new_status == IngestionJobStatus.FAILED
            else None
        )

    job.status = new_status.value


async def enqueue_page_jobs(
    session: AsyncSession,
    source_id: UUID,
    page_urls: list[str],
    *,
    redis_client=None,
) -> int:
    """Insert page jobs and publish a best-effort signal after DB commit."""
    unique_urls = list(dict.fromkeys(page_urls))
    if not unique_urls:
        return 0
    if any(len(url) > 2048 for url in unique_urls):
        raise ValueError("A page URL exceeds the maximum length of 2048.")

    values = [
        {
            "id": uuid4(),
            "source_id": source_id,
            "job_type": IngestionJobType.PAGE.value,
            "target_url": url,
            "status": IngestionJobStatus.PENDING.value,
            "attempt_count": 0,
        }
        for url in unique_urls
    ]

    statement = (
        pg_insert(IngestionJob)
        .values(values)
        .on_conflict_do_nothing(
            index_elements=[IngestionJob.source_id, IngestionJob.target_url],
            index_where=text(ACTIVE_PAGE_JOB_INDEX_PREDICATE),
        )
        .returning(IngestionJob.id)
    )
    result = await session.execute(statement)
    inserted_ids = result.scalars().all()

    # Never publish before this commit. If Redis is unavailable, PostgreSQL
    # polling will still discover these durable jobs.
    await session.commit()
    await publish_jobs_available(
        redis_client,
        job_count=len(inserted_ids),
        producer="page-job-enqueue",
    )
    return len(inserted_ids)
