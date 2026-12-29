from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from qdrant_client import AsyncQdrantClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.document import Document
from backend.models.source_sync_run import SourceSyncRun
from backend.models.source_sync_run_page import SourceSyncRunPage
from backend.services.vector_store import set_document_active_payload


def is_page_not_found_error(error: BaseException) -> bool:
    """Only explicit HTTP 404/410 responses are treated as removal evidence."""
    return getattr(error, "status_code", None) in {404, 410}


def apply_missing_observation(document: Document) -> bool:
    """Record one missing observation; return True when removal is confirmed."""
    document.missing_discovery_count = (document.missing_discovery_count or 0) + 1
    if (
        document.missing_discovery_count >= 2
        and document.is_active
        and document.removal_confirmed_at is None
    ):
        # Deactivate in PostgreSQL and synchronize the matching Qdrant points
        # before the surrounding transaction is committed.
        document.removal_confirmed_at = datetime.now(timezone.utc)
        document.is_active = False
        return True
    return False


def derive_page_outcome(results: list[dict]) -> tuple[str, UUID | None]:
    """Convert document-ingestion output to a stable lifecycle outcome."""
    for item in results:
        outcome = item.get("sync_outcome")
        document_id = item.get("document_id")
        if outcome in {"new", "changed", "unchanged"}:
            return outcome, UUID(str(document_id)) if document_id else None
    for item in results:
        document_id = item.get("document_id")
        if item.get("status") == "skipped":
            return "unchanged", UUID(str(document_id)) if document_id else None
        if item.get("status") == "indexed":
            return "changed", UUID(str(document_id)) if document_id else None
    return "failed", None


async def mark_page_job_started(session: AsyncSession, job_id: UUID) -> None:
    rows = await session.execute(
        select(SourceSyncRunPage).where(
            SourceSyncRunPage.ingestion_job_id == job_id,
            SourceSyncRunPage.status != "completed",
        )
    )
    for row in rows.scalars().all():
        row.status = "running"


async def _finalize_ready_runs(
    session: AsyncSession,
    run_ids: set[UUID],
    qdrant: AsyncQdrantClient,
) -> None:
    now = datetime.now(timezone.utc)
    for run_id in run_ids:
        run = await session.get(SourceSyncRun, run_id, with_for_update=True)
        if run is None or run.status != "discovery_completed":
            continue
        page_result = await session.execute(
            select(SourceSyncRunPage).where(
                SourceSyncRunPage.source_sync_run_id == run_id
            )
        )
        pages = list(page_result.scalars().all())
        if not pages or any(page.status != "completed" for page in pages):
            continue

        outcomes = [page.outcome for page in pages]
        newly_removed = sum(1 for outcome in outcomes if outcome == "removed")
        deactivated_document_ids: set[UUID] = set()

        # A successful, complete discovery snapshot is the only evidence used
        # for sitemap/category omissions. Incomplete snapshots never remove data.
        if run.discovery_complete:
            discovered_urls = {page.discovered_url for page in pages}
            documents_result = await session.execute(
                select(Document)
                .where(
                    Document.source_id == run.source_id,
                    Document.source_discovery_uri.is_not(None),
                    Document.is_active.is_(True),
                    Document.removal_confirmed_at.is_(None),
                )
                .with_for_update()
            )
            for document in documents_result.scalars().all():
                # An older, slow sync run must not remove a document that a
                # newer run has already rediscovered.
                if (
                    document.last_seen_at is not None
                    and document.last_seen_at > run.started_at
                ):
                    continue
                if document.source_discovery_uri not in discovered_urls:
                    if apply_missing_observation(document):
                        newly_removed += 1
                        deactivated_document_ids.add(document.id)

        # Qdrant is updated before PostgreSQL commits the inactive state. If
        # this write fails, the surrounding transaction is not committed.
        for document_id in deactivated_document_ids:
            await set_document_active_payload(
                qdrant, document_id, is_active=False
            )

        run.new_count = outcomes.count("new")
        run.changed_count = outcomes.count("changed")
        run.unchanged_count = outcomes.count("unchanged")
        run.failed_count = outcomes.count("failed") + outcomes.count("not_found")
        run.removed_count = newly_removed
        run.status = "completed_with_errors" if run.failed_count else "completed"
        run.completed_at = now


async def finalize_source_sync_runs(
    session: AsyncSession,
    run_ids: set[UUID],
    qdrant: AsyncQdrantClient,
) -> None:
    """Finalize runs whose discovered page jobs finished before discovery closed."""
    await _finalize_ready_runs(session, run_ids, qdrant)


async def record_direct_document_results(
    session: AsyncSession,
    run_id: UUID,
    source_id: UUID,
    results: list[dict],
    qdrant: AsyncQdrantClient,
) -> None:
    """Track directly ingested local files as completed children of a sync run."""
    for item in results:
        document_id = item.get("document_id")
        discovered_url = item.get("source_uri")
        if not document_id or not discovered_url:
            continue
        outcome = item.get("sync_outcome") or derive_page_outcome([item])[0]
        session.add(
            SourceSyncRunPage(
                source_sync_run_id=run_id,
                source_id=source_id,
                ingestion_job_id=None,
                document_id=UUID(str(document_id)),
                discovered_url=discovered_url,
                job_created=False,
                status="completed",
                outcome=outcome,
            )
        )
    await _finalize_ready_runs(session, {run_id}, qdrant)


async def record_page_job_success(
    session: AsyncSession,
    job_id: UUID,
    results: list[dict],
    qdrant: AsyncQdrantClient,
) -> None:
    outcome, document_id = derive_page_outcome(results)
    page_result = await session.execute(
        select(SourceSyncRunPage).where(
            SourceSyncRunPage.ingestion_job_id == job_id
        ).with_for_update()
    )
    pages = list(page_result.scalars().all())
    run_ids: set[UUID] = set()
    now = datetime.now(timezone.utc)
    for page in pages:
        page.status = "completed"
        page.outcome = outcome
        page.error_message = None
        page.completed_at = now
        if document_id is not None:
            page.document_id = document_id
        run_ids.add(page.source_sync_run_id)
    await _finalize_ready_runs(session, run_ids, qdrant)


async def record_page_job_failure(
    session: AsyncSession,
    job_id: UUID,
    *,
    error_message: str,
    terminal: bool,
    not_found: bool,
    qdrant: AsyncQdrantClient,
) -> None:
    page_result = await session.execute(
        select(SourceSyncRunPage)
        .where(SourceSyncRunPage.ingestion_job_id == job_id)
        .with_for_update()
    )
    pages = list(page_result.scalars().all())
    run_ids: set[UUID] = set()
    now = datetime.now(timezone.utc)

    # One PAGE job represents one fetch attempt. Multiple run links must not
    # turn the same 404 response into multiple missing observations.
    removal_confirmed_by_document: dict[UUID, bool] = {}
    if terminal and not_found:
        document_ids = {
            page.document_id for page in pages if page.document_id is not None
        }
        for document_id in document_ids:
            document = await session.get(
                Document, document_id, with_for_update=True
            )
            if document is not None:
                removal_confirmed_by_document[document_id] = (
                    apply_missing_observation(document)
                )

    for document_id, confirmed in removal_confirmed_by_document.items():
        if confirmed:
            await set_document_active_payload(
                qdrant, document_id, is_active=False
            )

    for page in pages:
        page.error_message = error_message[:4000]
        if not terminal:
            page.status = "queued"
            page.completed_at = None
            continue

        page.status = "completed"
        page.completed_at = now
        if not_found:
            page.outcome = (
                "removed"
                if removal_confirmed_by_document.get(page.document_id, False)
                else "not_found"
            )
        else:
            page.outcome = "failed"
        run_ids.add(page.source_sync_run_id)

    await _finalize_ready_runs(session, run_ids, qdrant)
