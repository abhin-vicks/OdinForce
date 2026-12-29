from datetime import datetime, timezone
from uuid import UUID, uuid4

from sqlalchemy import or_, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.document import Document
from backend.models.source_sync_run_page import SourceSyncRunPage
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
    sync_run_id: UUID | None = None,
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
    # Lock matching active PAGE jobs before inserting/linking. This prevents a job
    # from finishing between lookup and SourceSyncRunPage insertion.
    await session.execute(
        select(IngestionJob.id)
        .where(
            IngestionJob.source_id == source_id,
            IngestionJob.target_url.in_(unique_urls),
            IngestionJob.job_type == IngestionJobType.PAGE.value,
            IngestionJob.status.in_([
                IngestionJobStatus.PENDING.value,
                IngestionJobStatus.RUNNING.value,
            ]),
        )
        .with_for_update()
    )
    result = await session.execute(statement)
    inserted_ids = result.scalars().all()

    if sync_run_id is not None:
        # Resolve both newly inserted and already-active page jobs. A page job
        # may be associated with more than one sync run, so this is many-to-one.
        active_jobs_result = await session.execute(
            select(IngestionJob).where(
                IngestionJob.source_id == source_id,
                IngestionJob.target_url.in_(unique_urls),
                IngestionJob.job_type == IngestionJobType.PAGE.value,
                IngestionJob.status.in_([
                    IngestionJobStatus.PENDING.value,
                    IngestionJobStatus.RUNNING.value,
                ]),
            )
        )
        jobs_by_url = {job.target_url: job for job in active_jobs_result.scalars().all()}

        documents_result = await session.execute(
            select(Document).where(
                Document.source_id == source_id,
                or_(
                    Document.source_discovery_uri.in_(unique_urls),
                    Document.source_uri.in_(unique_urls),
                ),
            )
        )
        documents_by_uri = {}
        for document in documents_result.scalars().all():
            if document.source_discovery_uri:
                documents_by_uri[document.source_discovery_uri] = document
            documents_by_uri.setdefault(document.source_uri, document)

        existing_links_result = await session.execute(
            select(SourceSyncRunPage.discovered_url).where(
                SourceSyncRunPage.source_sync_run_id == sync_run_id
            )
        )
        existing_urls = set(existing_links_result.scalars().all())
        now = datetime.now(timezone.utc)
        inserted_set = set(inserted_ids)
        link_values = []
        for url in unique_urls:
            job = jobs_by_url.get(url)
            if job is None or url in existing_urls:
                continue
            document = documents_by_uri.get(url)
            if document is not None:
                # Discovery itself confirms the document was seen, even if its
                # subsequent fetch fails temporarily. Clear the missing counter,
                # but retain removal_confirmed_at until a successful fetch; that
                # marker distinguishes auto-removed documents from admin-disabled
                # documents when deciding whether a document may be reactivated.
                document.last_seen_at = now
                document.source_discovery_uri = url
                document.missing_discovery_count = 0
            link_values.append({
                "source_sync_run_id": sync_run_id,
                "source_id": source_id,
                "ingestion_job_id": job.id,
                "document_id": document.id if document is not None else None,
                "discovered_url": url,
                "job_created": job.id in inserted_set,
                "status": "queued",
            })
        if link_values:
            link_insert = pg_insert(SourceSyncRunPage).values(link_values).on_conflict_do_nothing(
                index_elements=[
                    SourceSyncRunPage.source_sync_run_id,
                    SourceSyncRunPage.discovered_url,
                ]
            )
            await session.execute(link_insert)

    # Never publish before this commit. If Redis is unavailable, PostgreSQL
    # polling will still discover these durable jobs.
    await session.commit()
    await publish_jobs_available(
        redis_client,
        job_count=len(inserted_ids),
        producer="page-job-enqueue",
    )
    return len(inserted_ids)
