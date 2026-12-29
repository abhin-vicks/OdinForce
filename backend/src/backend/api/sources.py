from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.dependencies import get_db_session
from backend.models import Source, SourceSyncRun
from backend.schemas.source import (
    SourceCreate,
    SourceResponse,
    SourceScheduleUpdate,
    SourceStatusUpdate,
)
from backend.schemas.source_sync_run import SourceSyncRunResponse
from backend.services.admin import require_admin
from backend.services.source_sync import default_sync_interval_seconds
from backend.services.vector_store import (
    set_source_active_payload,
    sync_source_active_payload_from_db,
)
from backend.services.ingestion_events import publish_jobs_available

router = APIRouter(prefix="/sources", tags=["Sources"])


@router.post("", response_model=SourceResponse, status_code=201)
async def create_source(
    source_data: SourceCreate,
    _admin: None = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
):
    now = datetime.now(timezone.utc)
    interval = source_data.sync_interval_seconds or default_sync_interval_seconds(
        source_data.source_type
    )
    source = Source(
        name=source_data.name,
        source_type=source_data.source_type,
        base_uri=source_data.base_uri,
        description=source_data.description,
        sync_interval_seconds=interval,
        next_sync_at=now,
    )
    session.add(source)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(
            status_code=409, detail="A source with this name already exists."
        ) from exc
    await session.refresh(source)
    return source


@router.get("", response_model=list[SourceResponse])
async def list_sources(session: AsyncSession = Depends(get_db_session)):
    result = await session.execute(select(Source).order_by(Source.name))
    return result.scalars().all()


@router.get("/{source_id}", response_model=SourceResponse)
async def get_source(
    source_id: UUID, session: AsyncSession = Depends(get_db_session)
):
    result = await session.execute(select(Source).where(Source.id == source_id))
    source = result.scalar_one_or_none()
    if source is None:
        raise HTTPException(status_code=404, detail="Source not found.")
    return source


@router.patch("/{source_id}/schedule", response_model=SourceResponse)
async def update_source_schedule(
    source_id: UUID,
    schedule_data: SourceScheduleUpdate,
    _admin: None = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
):
    source = await session.get(Source, source_id)
    if source is None:
        raise HTTPException(status_code=404, detail="Source not found.")
    source.sync_interval_seconds = schedule_data.sync_interval_seconds
    source.next_sync_at = datetime.now(timezone.utc) + timedelta(
        seconds=schedule_data.sync_interval_seconds
    )
    await session.commit()
    await session.refresh(source)
    return source


@router.get(
    "/{source_id}/sync-runs", response_model=list[SourceSyncRunResponse]
)
async def list_source_sync_runs(
    source_id: UUID,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _admin: None = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
):
    source = await session.get(Source, source_id)
    if source is None:
        raise HTTPException(status_code=404, detail="Source not found.")
    result = await session.execute(
        select(SourceSyncRun)
        .where(SourceSyncRun.source_id == source_id)
        .order_by(SourceSyncRun.started_at.desc())
        .limit(limit)
        .offset(offset)
    )
    return result.scalars().all()


@router.patch("/{source_id}/status", response_model=SourceResponse)
async def update_source_status(
    source_id: UUID,
    status_data: SourceStatusUpdate,
    request: Request,
    _admin: None = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
):
    result = await session.execute(
        select(Source)
        .where(Source.id == source_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    source = result.scalar_one_or_none()
    if source is None:
        raise HTTPException(status_code=404, detail="Source not found.")

    qdrant = request.app.state.qdrant_client
    if not status_data.is_active:
        # Disable Qdrant first while holding the source row lock. Indexing holds
        # a shared source lock during upsert, so no in-flight upsert can restore
        # an active payload after this operation.
        try:
            await set_source_active_payload(qdrant, source.id, is_active=False)
        except Exception as exc:
            await session.rollback()
            raise HTTPException(
                status_code=503,
                detail="Could not deactivate this source in the vector index; PostgreSQL status was not changed.",
            ) from exc
        source.is_active = False
        await session.commit()
    else:
        # Reactivate PostgreSQL first. If the vector update fails, retrieval
        # remains safely disabled until this endpoint is retried.
        source.is_active = True
        await session.commit()
        try:
            current_active = await sync_source_active_payload_from_db(
                session, qdrant, source.id
            )
            await session.commit()
        except Exception as exc:
            raise HTTPException(
                status_code=503,
                detail="Source is active in PostgreSQL, but its vector payload could not be reactivated. Retry this request to reconcile it.",
            ) from exc
        if current_active:
            await publish_jobs_available(
                request.app.state.redis,
                job_count=1,
                producer="source-reactivated",
            )

    await session.refresh(source)
    return source
