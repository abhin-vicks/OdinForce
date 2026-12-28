
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.dependencies import get_db_session
from backend.services.admin import require_admin
from backend.models import Source
from backend.schemas.source import (SourceCreate, SourceResponse, SourceStatusUpdate)
from uuid import UUID


router = APIRouter(
    prefix="/sources",
    tags=["Sources"],
)


@router.post("", response_model=SourceResponse, status_code=201)
async def create_source(
    source_data: SourceCreate,
    _admin: None = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
):
    source = Source(
        name=source_data.name,
        source_type=source_data.source_type,
        base_uri=source_data.base_uri,
        description=source_data.description,
    )

    session.add(source)

    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(
            status_code=409,
            detail="A source with this name already exists.",
        ) from exc

    await session.refresh(source)

    return source

@router.get("", response_model=list[SourceResponse])
async def list_sources(
    session: AsyncSession = Depends(get_db_session),
):
    result = await session.execute(
        select(Source).order_by(Source.name)
    )

    sources = result.scalars().all()

    return sources

@router.get("/{source_id}", response_model=SourceResponse)
async def get_source(
    source_id: UUID,
    session: AsyncSession = Depends(get_db_session),
):
    result = await session.execute(
        select(Source).where(Source.id == source_id)
    )

    source = result.scalar_one_or_none()

    if source is None:
        raise HTTPException(
            status_code=404,
            detail="Source not found.",
        )

    return source

@router.patch("/{source_id}/status", response_model=SourceResponse)
async def update_source_status(
    source_id: UUID,
    status_data: SourceStatusUpdate,
    _admin: None = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
):
    result = await session.execute(
        select(Source).where(Source.id == source_id)
    )

    source = result.scalar_one_or_none()

    if source is None:
        raise HTTPException(
            status_code=404,
            detail="Source not found.",
        )

    source.is_active = status_data.is_active

    await session.commit()
    await session.refresh(source)

    return source