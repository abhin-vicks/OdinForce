
import logging
from uuid import UUID

from sqlalchemy.ext.asyncio import async_sessionmaker, AsyncSession

from backend.models.ingestion_job import (
    IngestionJob,
    IngestionJobStatus,
)
from backend.services.ingestion_jobs import transition_ingestion_job


logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 3

def should_retry(attempt_count: int) -> bool:
    return attempt_count < MAX_ATTEMPTS

async def process_job(
    job_id: UUID,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        job = await session.get(IngestionJob, job_id)

        if job is None:
            logger.error("Ingestion job %s not found.", job_id)
            return

        if job.status != IngestionJobStatus.RUNNING.value:
            logger.warning(
                "Job %s is not running. Current status: %s",
                job_id,
                job.status,
            )
            return

        try:
            logger.info("Processing ingestion job: %s", job_id)

            # Actual ingestion pipeline will be implemented here.

            transition_ingestion_job(
                job,
                IngestionJobStatus.COMPLETED,
            )

            await session.commit()

            logger.info("Job %s completed.", job_id)

        except Exception as exc:
            await session.rollback()

            job = await session.get(IngestionJob, job_id)

            if job is not None:
                if not should_retry(job.attempt_count):
                    transition_ingestion_job(
                        job,
                        IngestionJobStatus.FAILED,
                        error_message=str(exc),
                    )
                else:
                    transition_ingestion_job(
                        job,
                        IngestionJobStatus.PENDING,
                        error_message=str(exc),
                    )

                await session.commit()

            logger.exception("Job %s failed.", job_id)
