
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.dependencies import get_db_session
from backend.models import Document
from backend.schemas.document import (
    DocumentCreate,
    DocumentResponse,
    DocumentStatusUpdate,
)
from backend.services.admin import require_admin
from backend.services.vector_store import (
    set_document_active_payload,
    sync_document_active_payload_from_db,
)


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


@router.patch("/{document_id}/status", response_model=DocumentResponse)
async def update_document_status(
    document_id: UUID,
    status_data: DocumentStatusUpdate,
    request: Request,
    _admin: None = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
):
    result = await session.execute(
        select(Document)
        .where(Document.id == document_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    document = result.scalar_one_or_none()
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found.")

    qdrant = request.app.state.qdrant_client
    if not status_data.is_active:
        # Deactivate existing vectors before committing the DB state. Indexing
        # holds a shared document lock while upserting, preventing stale writes.
        try:
            await set_document_active_payload(
                qdrant, document.id, is_active=False
            )
        except Exception as exc:
            await session.rollback()
            raise HTTPException(
                status_code=503,
                detail="Could not deactivate this document in the vector index; PostgreSQL status was not changed.",
            ) from exc
        document.is_active = False
        document.missing_discovery_count = 0
        document.removal_confirmed_at = None
        await session.commit()
    else:
        # An inactive source remains filtered out by source_is_active even when
        # this document itself is reactivated.
        document.is_active = True
        document.missing_discovery_count = 0
        document.removal_confirmed_at = None
        await session.commit()
        try:
            await sync_document_active_payload_from_db(
                session, qdrant, document.id
            )
            await session.commit()
        except Exception as exc:
            raise HTTPException(
                status_code=503,
                detail="Document is active in PostgreSQL, but its vector payload could not be reactivated. Retry this request to reconcile it.",
            ) from exc

    await session.refresh(document)
    return document
