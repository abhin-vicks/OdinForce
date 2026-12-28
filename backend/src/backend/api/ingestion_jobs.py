from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.dependencies import get_db_session
from backend.models.ingestion_job import IngestionJob, IngestionJobStatus, IngestionJobType
from backend.models.source import Source
from backend.schemas.ingestion_job import IngestionJobCreate, IngestionJobResponse
from backend.services.admin import require_admin
from backend.services.ingestion_events import publish_jobs_available

router = APIRouter(prefix="/ingestion-jobs", tags=["Ingestion Jobs"])


@router.post(
    "",
    response_model=IngestionJobResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_ingestion_job(
    payload: IngestionJobCreate,
    request: Request,
    _admin: None = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
):
    source = await session.get(Source, payload.source_id)
    if source is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Source not found.",
        )

    job = IngestionJob(
        source_id=payload.source_id,
        job_type=IngestionJobType.SOURCE.value,
        status=IngestionJobStatus.PENDING.value,
    )
    session.add(job)
    await session.commit()
    await session.refresh(job)

    # The job is durable now. A Redis outage must not turn a successful
    # PostgreSQL enqueue into an API failure; worker fallback polling recovers it.
    await publish_jobs_available(
        request.app.state.redis,
        job_count=1,
        producer="source-job-api",
    )
    return job


@router.get("", response_model=list[IngestionJobResponse])
async def list_ingestion_jobs(
    limit: int = 20,
    offset: int = 0,
    _admin: None = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
):
    statement = (
        select(IngestionJob)
        .order_by(IngestionJob.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    result = await session.execute(statement)
    return result.scalars().all()


@router.get("/{job_id}", response_model=IngestionJobResponse)
async def get_ingestion_job(
    job_id: UUID,
    _admin: None = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
):
    job = await session.get(IngestionJob, job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ingestion job not found.",
        )
    return job
