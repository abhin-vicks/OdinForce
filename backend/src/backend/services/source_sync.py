from datetime import datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession
from qdrant_client import AsyncQdrantClient

from backend.config import get_settings
from backend.ingestion.embeddings import EmbeddingService
from backend.models.source import Source
from backend.models.source_sync_run import SourceSyncRun
from backend.services.source_ingestion import ingest_source
from backend.services.source_reconciliation import finalize_source_sync_runs
from backend.services.source_reconciliation import record_direct_document_results

DEFAULT_SYNC_INTERVALS = {
    "mediawiki": 12 * 60 * 60,
    "website": 24 * 60 * 60,
    "video": 24 * 60 * 60,
    "text": 24 * 60 * 60,
}


def default_sync_interval_seconds(source_type: str) -> int:
    return DEFAULT_SYNC_INTERVALS.get(source_type.casefold(), 24 * 60 * 60)


def calculate_failure_backoff(
    consecutive_failures: int, base_seconds: int, max_seconds: int
) -> int:
    if consecutive_failures <= 0:
        return 0
    if base_seconds <= 0 or max_seconds <= 0:
        raise ValueError("Backoff bounds must be positive.")
    exponent = min(consecutive_failures - 1, 30)
    return min(base_seconds * (2 ** exponent), max_seconds)


def summarize_sync_results(results: list[dict]) -> dict[str, int]:
    discovered = sum(int(item.get("urls_discovered", 0) or 0) for item in results)
    queued = sum(int(item.get("jobs_created", 0) or 0) for item in results)
    already_queued = sum(
        int(item.get("already_queued", 0) or 0) for item in results
    )
    failed = sum(1 for item in results if item.get("status") == "failed")
    # Text sources ingest directly; their per-document outcomes are available
    # immediately. Website/MediaWiki/video outcomes are finalized by child jobs.
    has_child_jobs = any(item.get("status") == "discovered" for item in results)
    if discovered == 0 and results and not has_child_jobs:
        discovered = len(results)
    summary = {
        "discovered_count": discovered,
        "queued_count": queued,
        "already_queued_count": already_queued,
        "failed_count": failed,
    }
    if not has_child_jobs:
        outcomes = [item.get("sync_outcome") for item in results]
        summary.update({
            "new_count": outcomes.count("new"),
            "changed_count": outcomes.count("changed"),
            "unchanged_count": outcomes.count("unchanged"),
            "removed_count": 0,
        })
    return summary


async def run_source_sync(
    db: AsyncSession,
    qdrant: AsyncQdrantClient,
    source: Source,
    embedding_service: EmbeddingService,
    *,
    redis_client=None,
) -> list[dict]:
    """Run source discovery and persist its operational history.

    A successful C1 run means discovery completed and child page jobs were
    committed. Document-level new/changed/removed counts are intentionally
    left for C2, when page-job outcomes and complete discovery snapshots exist.
    """
    source_id = source.id
    started_at = datetime.now(timezone.utc)
    run = SourceSyncRun(
        source_id=source_id,
        started_at=started_at,
        status="running",
        discovery_complete=False,
    )
    source.last_checked_at = started_at
    db.add(run)
    await db.commit()
    await db.refresh(run)
    run_id = run.id

    try:
        results = await ingest_source(
            db=db,
            qdrant=qdrant,
            source=source,
            embedding_service=embedding_service,
            redis_client=redis_client,
            sync_run_id=run_id,
        )
        completed_at = datetime.now(timezone.utc)
        summary = summarize_sync_results(results)
        run = await db.get(SourceSyncRun, run_id)
        current_source = await db.get(Source, source_id)
        if run is None or current_source is None:
            raise RuntimeError("Source sync records disappeared during execution.")

        run.discovery_complete = all(
            bool(item.get("discovery_complete", True)) for item in results
        )
        run.status = "discovery_completed"
        run.completed_at = None
        for field, value in summary.items():
            setattr(run, field, value)
        if source.source_type == "text":
            await record_direct_document_results(db, run_id, source_id, results, qdrant)

        # A fast page worker may finish before this source job closes discovery.
        # Re-check now so an earlier callback cannot leave the run stuck.
        await db.flush()
        await finalize_source_sync_runs(db, {run_id}, qdrant)

        current_source.last_successful_sync_at = completed_at
        current_source.next_sync_at = completed_at + timedelta(
            seconds=current_source.sync_interval_seconds
        )
        current_source.consecutive_failures = 0
        current_source.last_error = None
        await db.commit()
        return results

    except Exception as exc:
        await db.rollback()
        failed_at = datetime.now(timezone.utc)
        run = await db.get(SourceSyncRun, run_id)
        current_source = await db.get(Source, source_id)
        if run is not None:
            run.status = "failed"
            run.completed_at = failed_at
            run.error_message = str(exc)[:4000]
            run.failed_count = max(run.failed_count or 0, 1)
        if current_source is not None:
            failures = (current_source.consecutive_failures or 0) + 1
            current_source.consecutive_failures = failures
            current_source.last_error = str(exc)[:4000]
            settings = get_settings()
            delay = calculate_failure_backoff(
                failures,
                settings.SOURCE_SYNC_FAILURE_BACKOFF_BASE_SECONDS,
                settings.SOURCE_SYNC_FAILURE_BACKOFF_MAX_SECONDS,
            )
            current_source.next_sync_at = failed_at + timedelta(seconds=delay)
        await db.commit()
        raise
