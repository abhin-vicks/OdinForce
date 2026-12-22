
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.ingestion_job import (
    IngestionJob,
    IngestionJobStatus,
)
from backend.services.ingestion_jobs import transition_ingestion_job


async def claim_next_job(
    session: AsyncSession,
) -> IngestionJob | None:
    statement = (
        select(IngestionJob)
        .where(
            IngestionJob.status == IngestionJobStatus.PENDING.value
        )
        .order_by(IngestionJob.created_at.asc())
        .limit(1)
        .with_for_update(skip_locked=True)
    )

    result = await session.execute(statement)
    job = result.scalar_one_or_none()

    if job is None:
        return None

    transition_ingestion_job(
        job,
        IngestionJobStatus.RUNNING,
    )

    return job
