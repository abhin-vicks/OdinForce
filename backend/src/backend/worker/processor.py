
import asyncio
import logging
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, AsyncSession
from qdrant_client import AsyncQdrantClient

from backend.models.ingestion_job import (
    IngestionJob,
    IngestionJobStatus,
)
from backend.models.source import Source
from backend.services.ingestion_jobs import transition_ingestion_job
from backend.services.source_ingestion import ingest_source
from backend.ingestion.embeddings import EmbeddingService
from backend.worker.jobs import refresh_job_heartbeat, MAX_ATTEMPTS


logger = logging.getLogger(__name__)

HEARTBEAT_INTERVAL_SECONDS = 30


def should_retry(attempt_count: int) -> bool:
    return attempt_count < MAX_ATTEMPTS


async def heartbeat_job(
    job_id: UUID,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    while True:
        await asyncio.sleep(HEARTBEAT_INTERVAL_SECONDS)

        async with session_factory() as session:
            is_alive = await refresh_job_heartbeat(session, job_id)
            await session.commit()

        if not is_alive:
            logger.warning(
                "Stopping heartbeat for job %s: job is no longer running.",
                job_id,
            )
            return


async def execute_job(
    job_id: UUID,
    session_factory: async_sessionmaker[AsyncSession],
    qdrant: AsyncQdrantClient,
    embedding_service: EmbeddingService,
) -> list[dict]:
    """
    Load the source associated with an ingestion job
    and ingest all its documents.
    """

    async with session_factory() as session:
        job = await session.get(IngestionJob, job_id)

        if job is None:
            raise ValueError(f"Ingestion job not found: {job_id}")

        source = await session.get(Source, job.source_id)

        if source is None:
            raise ValueError(
                f"Source not found for ingestion job: {job_id}"
            )

        logger.info(
            "Starting ingestion job %s for source %s",
            job_id,
            source.name,
        )

        results = await ingest_source(
            db=session,
            qdrant=qdrant,
            source=source,
            embedding_service=embedding_service,
        )

        logger.info(
            "Ingestion job %s processed %s documents.",
            job_id,
            len(results),
        )

        return results


async def get_owned_running_job(
    session: AsyncSession,
    job_id: UUID,
    current_attempt: int,
) -> IngestionJob | None:
    statement = (
        select(IngestionJob)
        .where(
            IngestionJob.id == job_id,
            IngestionJob.status == IngestionJobStatus.RUNNING.value,
            IngestionJob.attempt_count == current_attempt,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    result = await session.execute(statement)
    return result.scalar_one_or_none()


async def process_job(
    job_id: UUID,
    session_factory: async_sessionmaker[AsyncSession],
    qdrant: AsyncQdrantClient,
    embedding_service: EmbeddingService,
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

        current_attempt = job.attempt_count

    heartbeat_task = asyncio.create_task(
        heartbeat_job(job_id, session_factory)
    )

    try:
        await execute_job(
            job_id=job_id,
            session_factory=session_factory,
            qdrant=qdrant,
            embedding_service=embedding_service,
        )

        async with session_factory() as session:
            owned_job = await get_owned_running_job(
                session,
                job_id,
                current_attempt,
            )

            if owned_job is None:
                logger.warning(
                    "Job %s attempt %s lost ownership. "
                    "Skipping completion.",
                    job_id,
                    current_attempt,
                )
                return

            transition_ingestion_job(
                owned_job,
                IngestionJobStatus.COMPLETED,
            )
            await session.commit()

        logger.info("Job %s completed.", job_id)

    except Exception as exc:
        async with session_factory() as session:
            owned_job = await get_owned_running_job(
                session,
                job_id,
                current_attempt,
            )

            if owned_job is None:
                logger.warning(
                    "Job %s attempt %s lost ownership after failure.",
                    job_id,
                    current_attempt,
                )
                return

            if not should_retry(current_attempt):
                transition_ingestion_job(
                    owned_job,
                    IngestionJobStatus.FAILED,
                    error_message=str(exc),
                )
            else:
                transition_ingestion_job(
                    owned_job,
                    IngestionJobStatus.PENDING,
                    error_message=str(exc),
                )

            await session.commit()

        logger.exception("Job %s failed.", job_id)

    finally:
        heartbeat_task.cancel()

        try:
            await heartbeat_task
        except asyncio.CancelledError:
            pass
