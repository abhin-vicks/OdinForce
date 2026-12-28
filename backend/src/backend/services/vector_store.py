
from uuid import UUID

from qdrant_client import AsyncQdrantClient, models
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.config import get_settings
from backend.ingestion.embeddings import EmbeddingService
from backend.models.chunk import DocumentChunk
from backend.models.document import Document


settings = get_settings()


async def ensure_collection(client: AsyncQdrantClient) -> None:
    collection_name = settings.QDRANT_COLLECTION_NAME

    collections = await client.get_collections()

    if any(
        collection.name == collection_name
        for collection in collections.collections
    ):
        return

    await client.create_collection(
        collection_name=collection_name,
        vectors_config=models.VectorParams(
            size=settings.EMBEDDING_DIMENSION,
            distance=models.Distance.COSINE,
        ),
    )


def _extract_section_heading(chunk: str) -> str | None:
    first_line = chunk.splitlines()[0].strip() if chunk.strip() else ""

    if " > " in first_line:
        return first_line

    return None


async def index_document_chunks(
    db: AsyncSession,
    qdrant: AsyncQdrantClient,
    document_id: UUID,
    chunks: list[str],
    embedding_service: EmbeddingService,
    chunk_metadata: list[dict] | None = None,
) -> int:
    if not chunks:
        return 0

    if chunk_metadata is not None and len(chunk_metadata) != len(chunks):
        raise ValueError("Chunk metadata count must match chunk count.")

    document = await db.get(Document, document_id)

    if document is None:
        raise ValueError(f"Document not found: {document_id}")

    collection_name = settings.QDRANT_COLLECTION_NAME

    embeddings = embedding_service.embed_documents(chunks)

    if len(embeddings) != len(chunks):
        raise ValueError("Embedding count does not match chunk count.")

    result = await db.execute(
        select(DocumentChunk).where(
            DocumentChunk.document_id == document_id
        )
    )

    existing_records = {
        record.chunk_index: record
        for record in result.scalars().all()
    }

    chunk_records = []

    for index in range(len(chunks)):
        record = existing_records.get(index)

        if record is None:
            record = DocumentChunk(
                document_id=document_id,
                chunk_index=index,
            )
            db.add(record)

        if chunk_metadata is not None:
            metadata = chunk_metadata[index]
            record.start_seconds = metadata.get("start_seconds")
            record.end_seconds = metadata.get("end_seconds")
        chunk_records.append(record)

    stale_records = [
        record
        for index, record in existing_records.items()
        if index >= len(chunks)
    ]

    await db.flush()
    await db.commit()

    document_metadata = {
        "document_id": str(document_id),
        "document_title": document.title,
        "source_uri": document.source_uri,
        "canonical_url": document.source_uri,
        "source_id": str(document.source_id) if document.source_id else None,
        "source_type": document.source_type,
        "media_type": document.media_type,
        "description": document.description,
        "language": document.language,
        "license_name": document.license_name,
        "license_url": document.license_url,
        "attribution": document.attribution,
        "external_revision_id": document.external_revision_id,
        "external_revision_timestamp": (
            document.external_revision_timestamp.isoformat()
            if document.external_revision_timestamp
            else None
        ),
    }

    document_metadata = {
        key: value
        for key, value in document_metadata.items()
        if value is not None
    }

    points = []

    for record, chunk, embedding in zip(
        chunk_records,
        chunks,
        embeddings,
    ):
        payload = {
            **document_metadata,
            "chunk_index": record.chunk_index,
            "text": chunk,
        }

        if record.start_seconds is not None:
            payload["start_seconds"] = record.start_seconds
        if record.end_seconds is not None:
            payload["end_seconds"] = record.end_seconds
        if document.media_type == "video" and record.start_seconds is not None:
            payload["timestamp_url"] = (
                f"{document.source_uri}&t={int(record.start_seconds)}s"
            )

        heading = _extract_section_heading(chunk)

        if heading:
            payload["section_heading"] = heading

        points.append(
            models.PointStruct(
                id=str(record.id),
                vector=embedding,
                payload=payload,
            )
        )

    await qdrant.upsert(
        collection_name=collection_name,
        points=points,
        wait=True,
    )

    if stale_records:
        stale_point_ids = [
            str(record.id)
            for record in stale_records
        ]

        await qdrant.delete(
            collection_name=collection_name,
            points_selector=models.PointIdsList(
                points=stale_point_ids
            ),
            wait=True,
        )

        for record in stale_records:
            await db.delete(record)

        await db.commit()

    return len(points)


async def search_chunks(
    qdrant: AsyncQdrantClient,
    query: str,
    embedding_service: EmbeddingService,
    limit: int = 5,
) -> list[models.ScoredPoint]:
    query_embedding = embedding_service.embed_query(query)

    response = await qdrant.query_points(
        collection_name=settings.QDRANT_COLLECTION_NAME,
        query=query_embedding,
        limit=limit,
        with_payload=True,
    )

    return response.points
