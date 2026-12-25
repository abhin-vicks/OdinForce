import hashlib
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from qdrant_client import AsyncQdrantClient

from backend.models.document import Document
from backend.models.source import Source
from backend.ingestion.pipeline import ingest_text_file
from backend.ingestion.embeddings import EmbeddingService
from backend.services.vector_store import index_document_chunks


async def ingest_text_document(
    db: AsyncSession,
    qdrant: AsyncQdrantClient,
    source: Source,
    file_path: Path,
    embedding_service: EmbeddingService,
) -> dict:
    """
    Ingest one text file belonging to a registered source.
    """

    checksum = hashlib.sha256(file_path.read_bytes()).hexdigest()
    source_uri = file_path.as_uri()

    statement = select(Document).where(
        Document.source_id == source.id,
        Document.source_uri == source_uri,
    )

    result = await db.execute(statement)
    document = result.scalar_one_or_none()

    # Skip processing when the document has not changed.
    if (
        document is not None
        and document.checksum == checksum
        and document.status == "indexed"
    ):
        return {
            "document_id": str(document.id),
            "filename": file_path.name,
            "status": "skipped",
            "chunks_indexed": 0,
        }

    if document is None:
        document = Document(
            source_id=source.id,
            title=file_path.stem,
            source_type=source.source_type,
            media_type="text",
            source_uri=source_uri,
            original_filename=file_path.name,
            content_type="text/plain",
            checksum=checksum,
            status="processing",
        )
        db.add(document)
    else:
        document.checksum = checksum
        document.status = "processing"

    await db.commit()
    await db.refresh(document)

    # Preserve the ID because rollback can expire ORM objects.
    document_id = document.id

    try:
        chunks = ingest_text_file(file_path)

        if not chunks:
            raise ValueError(f"No text chunks extracted from {file_path}")

        chunks_indexed = await index_document_chunks(
            db=db,
            qdrant=qdrant,
            document_id=document.id,
            chunks=chunks,
            embedding_service=embedding_service,
        )

        document.status = "indexed"
        await db.commit()

        return {
            "document_id": str(document.id),
            "filename": file_path.name,
            "status": "indexed",
            "chunks_indexed": chunks_indexed,
        }

    except Exception:
        await db.rollback()

        document = await db.get(Document, document_id)
        if document is not None:
            document.status = "failed"
            await db.commit()

        raise
