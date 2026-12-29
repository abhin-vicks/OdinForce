import asyncio
import logging
from uuid import UUID

from qdrant_client import AsyncQdrantClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.config import Settings, get_settings
from backend.ingestion.embeddings import EmbeddingService
from backend.ingestion.video import validate_curated_video_page_url
from backend.models.ingestion_job import IngestionJob, IngestionJobStatus, IngestionJobType
from backend.models.source import Source
from backend.services.documents import ingest_mediawiki_document, ingest_web_document
from backend.services.ingestion_jobs import transition_ingestion_job
from backend.services.source_sync import run_source_sync
from backend.services.lifecycle import SourceInactiveError
from backend.services.source_reconciliation import (
    mark_page_job_started,
    record_page_job_failure,
    record_page_job_success,
    is_page_not_found_error,
)
from backend.services.source_ingestion import validate_source_page_url
from backend.services.video_document_ingestion import ingest_video_document
from backend.worker.jobs import MAX_ATTEMPTS, refresh_job_heartbeat

logger = logging.getLogger(__name__)


def should_retry(attempt_count: int) -> bool:
    return attempt_count < MAX_ATTEMPTS


async def heartbeat_job(
    job_id: UUID,
    session_factory: async_sessionmaker[AsyncSession],
    *,
    interval_seconds: int | None = None,
) -> None:
    interval = interval_seconds or get_settings().WORKER_HEARTBEAT_INTERVAL_SECONDS
    while True:
        await asyncio.sleep(interval)
        try:
            async with session_factory() as session:
                is_alive = await refresh_job_heartbeat(session, job_id)
                await session.commit()
        except asyncio.CancelledError:
            raise
        except Exception:
            # A transient heartbeat DB failure must not permanently kill the
            # heartbeat task. Stale recovery remains the ultimate crash guard.
            logger.exception("Heartbeat update failed for job %s; it will retry.", job_id)
            continue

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
    *,
    redis_client=None,
) -> list[dict]:
    """Execute a source-discovery job or one individual page job."""
    async with session_factory() as session:
        job = await session.get(IngestionJob, job_id)
        if job is None:
            raise ValueError(f"Ingestion job not found: {job_id}")
        source = await session.get(Source, job.source_id)
        if source is None:
            raise ValueError(f"Source not found for ingestion job: {job_id}")
        if not source.is_active:
            raise SourceInactiveError(
                f"Source is inactive; job {job_id} will remain pending: {source.name}"
            )

        logger.info(
            "Starting ingestion job %s: type=%s source=%s",
            job_id,
            job.job_type,
            source.name,
        )

        if job.job_type == IngestionJobType.SOURCE.value:
            results = await run_source_sync(
                db=session,
                qdrant=qdrant,
                source=source,
                embedding_service=embedding_service,
                redis_client=redis_client,
            )
        elif job.job_type == IngestionJobType.PAGE.value:
            if not job.target_url:
                raise ValueError(f"Page ingestion job has no target URL: {job_id}")

            if source.source_type == "video":
                page_url = validate_curated_video_page_url(source.base_uri, job.target_url)
                result = await ingest_video_document(
                    db=session,
                    qdrant=qdrant,
                    source=source,
                    page_url=page_url,
                    embedding_service=embedding_service,
                )
            elif source.source_type == "mediawiki":
                page_url = validate_source_page_url(source, job.target_url)
                result = await ingest_mediawiki_document(
                    db=session,
                    qdrant=qdrant,
                    source=source,
                    page_url=page_url,
                    embedding_service=embedding_service,
                )
            elif source.source_type == "website":
                page_url = validate_source_page_url(source, job.target_url)
                result = await ingest_web_document(
                    db=session,
                    qdrant=qdrant,
                    source=source,
                    page_url=page_url,
                    embedding_service=embedding_service,
                )
            else:
                raise ValueError(f"Unsupported page source type: {source.source_type}")
            results = [result]
        else:
            raise ValueError(f"Unsupported ingestion job type: {job.job_type}")

        logger.info("Ingestion job %s produced %s result(s).", job_id, len(results))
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
    *,
    redis_client=None,
    settings: Settings | None = None,
) -> None:
    settings = settings or get_settings()
    async with session_factory() as session:
        job = await session.get(IngestionJob, job_id)
        if job is None:
            logger.error("Ingestion job %s not found.", job_id)
            return
        if job.status != IngestionJobStatus.RUNNING.value:
            logger.warning("Job %s is not running. Current status: %s", job_id, job.status)
            return
        current_attempt = job.attempt_count
        is_page_job = job.job_type == IngestionJobType.PAGE.value
        if is_page_job:
            await mark_page_job_started(session, job_id)
            await session.commit()

    heartbeat_task = asyncio.create_task(
        heartbeat_job(
            job_id,
            session_factory,
            interval_seconds=settings.WORKER_HEARTBEAT_INTERVAL_SECONDS,
        ),
        name=f"odinforce-heartbeat-{job_id}",
    )

    try:
        results = await execute_job(
            job_id=job_id,
            session_factory=session_factory,
            qdrant=qdrant,
            embedding_service=embedding_service,
            redis_client=redis_client,
        )
        async with session_factory() as session:
            owned_job = await get_owned_running_job(session, job_id, current_attempt)
            if owned_job is None:
                logger.warning(
                    "Job %s attempt %s lost ownership. Skipping completion.",
                    job_id,
                    current_attempt,
                )
                return
            transition_ingestion_job(owned_job, IngestionJobStatus.COMPLETED)
            if owned_job.job_type == IngestionJobType.PAGE.value:
                await record_page_job_success(session, job_id, results, qdrant)
            await session.commit()
        logger.info("Job %s completed.", job_id)

    except asyncio.CancelledError:
        # Leave the durable job RUNNING. Stale-job recovery will retry it after
        # its heartbeat expires; cancellation must not falsely mark it complete.
        raise
    except Exception as exc:
        async with session_factory() as session:
            owned_job = await get_owned_running_job(session, job_id, current_attempt)
            if owned_job is None:
                logger.warning("Job %s attempt %s lost ownership after failure.", job_id, current_attempt)
                return
            not_found = is_page_not_found_error(exc)
            source_inactive = isinstance(exc, SourceInactiveError)
            terminal_failure = (
                not source_inactive
                and (not_found or not should_retry(current_attempt))
            )
            if terminal_failure:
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
            if owned_job.job_type == IngestionJobType.PAGE.value:
                await record_page_job_failure(
                    session,
                    job_id,
                    error_message=str(exc),
                    terminal=terminal_failure,
                    not_found=not_found,
                    qdrant=qdrant,
                )
            await session.commit()
        logger.exception("Job %s failed.", job_id)
    finally:
        heartbeat_task.cancel()
        try:
            await heartbeat_task
        except asyncio.CancelledError:
            pass
