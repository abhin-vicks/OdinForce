
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.dependencies import get_db_session
from backend.models import Document
from backend.schemas.document import DocumentCreate, DocumentResponse
from backend.services.admin import require_admin


router = APIRouter(
    prefix="/documents",
    tags=["Documents"],
)


@router.post("", response_model=DocumentResponse, status_code=201)
async def create_document(
    document_data: DocumentCreate,
    _admin: None = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
):
    document = Document(
        universe_id=document_data.universe_id,
        source_id=document_data.source_id,
        title=document_data.title,
        source_type=document_data.source_type,
        media_type=document_data.media_type,
        source_uri=document_data.source_uri,
        original_filename=document_data.original_filename,
        content_type=document_data.content_type,
        checksum=document_data.checksum,
    )

    session.add(document)

    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(
            status_code=400,
            detail="Invalid document data or database constraint violation.",
        ) from exc

    await session.refresh(document)

    return document
