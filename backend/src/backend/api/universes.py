
from uuid import UUID
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import IntegrityError
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.dependencies import get_db_session
from backend.services.admin import require_admin
from backend.models import Universe

router = APIRouter(
    prefix="/universes",
    tags=["Universes"],
)

class UniverseCreate(BaseModel):
    name: str
    slug: str

class UniverseResponse(BaseModel):
    id: UUID
    name: str
    slug: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


@router.get("", response_model=list[UniverseResponse])
async def list_universes(
    session: AsyncSession = Depends(get_db_session),
):
    result = await session.execute(
        select(Universe).order_by(Universe.name)
    )

    return result.scalars().all()


@router.post("", response_model=UniverseResponse, status_code=201)
async def create_universe(
    universe_data: UniverseCreate,
    _admin: None = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
):
    universe = Universe(
        name=universe_data.name,
        slug=universe_data.slug,
    )

    session.add(universe)

    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()

        if getattr(exc.orig, "sqlstate", None) == "23505":
            raise HTTPException(
                status_code=409,
                detail="A universe with this name or slug already exists.",
            ) from exc

        raise

    await session.refresh(universe)

    return universe


@router.get("/{universe_id}", response_model=UniverseResponse)
async def get_universe(
    universe_id: UUID,
    session: AsyncSession = Depends(get_db_session),
):
    result = await session.execute(
        select(Universe).where(Universe.id == universe_id)
    )

    universe = result.scalar_one_or_none()

    if universe is None:
        raise HTTPException(
            status_code=404,
            detail="Universe not found.",
        )

    return universe
