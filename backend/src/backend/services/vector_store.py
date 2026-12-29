import asyncio
from uuid import UUID

from qdrant_client import AsyncQdrantClient, models
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.config import get_settings
from backend.ingestion.embeddings import EmbeddingService
from backend.models.chunk import DocumentChunk
from backend.models.document import Document
from backend.models.source import Source
from backend.services.lifecycle import SourceInactiveError

settings = get_settings()


def active_document_filter() -> models.Filter:
    """Return the mandatory lifecycle filter used by every RAG search."""
    return models.Filter(
        must=[
            models.FieldCondition(
                key="is_active", match=models.MatchValue(value=True)
            ),
            models.FieldCondition(
                key="source_is_active", match=models.MatchValue(value=True)
            ),
        ]
    )


def _document_payload_filter(document_id: UUID) -> models.Filter:
    return models.Filter(
        must=[
            models.FieldCondition(
                key="document_id",
                match=models.MatchValue(value=str(document_id)),
            )
        ]
    )


def _source_payload_filter(source_id: UUID) -> models.Filter:
    return models.Filter(
        must=[
            models.FieldCondition(
                key="source_id",
                match=models.MatchValue(value=str(source_id)),
            )
        ]
    )


async def set_document_active_payload(
    qdrant: AsyncQdrantClient,
    document_id: UUID,
    *,
    is_active: bool,
) -> None:
    """Synchronize one document's active flag without touching its source flag."""
    await qdrant.set_payload(
        collection_name=settings.QDRANT_COLLECTION_NAME,
        payload={"is_active": is_active},
        points=_document_payload_filter(document_id),
        wait=True,
    )


async def set_source_active_payload(
    qdrant: AsyncQdrantClient,
    source_id: UUID,
    *,
    is_active: bool,
) -> None:
    """Synchronize a source flag across all of its existing vector points."""
    await qdrant.set_payload(
        collection_name=settings.QDRANT_COLLECTION_NAME,
        payload={"source_is_active": is_active},
        points=_source_payload_filter(source_id),
        wait=True,
    )


async def sync_document_active_payload_from_db(
    db: AsyncSession,
    qdrant: AsyncQdrantClient,
    document_id: UUID,
) -> bool | None:
    """Write the current document state while holding a shared row lock."""
    result = await db.execute(
        select(Document)
        .where(Document.id == document_id)
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    )
    document = result.scalar_one_or_none()
    if document is None:
        return None
    is_active = bool(document.is_active)
    await set_document_active_payload(qdrant, document_id, is_active=is_active)
    return is_active


async def sync_source_active_payload_from_db(
    db: AsyncSession,
    qdrant: AsyncQdrantClient,
    source_id: UUID,
) -> bool | None:
    """Write the current source state while holding a shared row lock."""
    result = await db.execute(
        select(Source)
        .where(Source.id == source_id)
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    )
    source = result.scalar_one_or_none()
    if source is None:
        return None
    is_active = bool(source.is_active)
    await set_source_active_payload(qdrant, source_id, is_active=is_active)
    return is_active


async def backfill_document_lifecycle_payloads(
    db: AsyncSession,
    qdrant: AsyncQdrantClient,
) -> int:
    """Backfill lifecycle payloads from PostgreSQL without changing vectors."""
    statement = (
        select(Document.id, Document.is_active, Source.is_active)
        .outerjoin(Source, Source.id == Document.source_id)
        .order_by(Document.id)
    )
    result = await db.execute(statement)
    rows = result.all()

    for document_id, document_is_active, source_is_active in rows:
        # Documents without a parent source remain eligible based on their own
        # lifecycle flag. A dangling source reference is impossible under the FK.
        effective_source_active = (
            True if source_is_active is None else bool(source_is_active)
        )
        await qdrant.set_payload(
            collection_name=settings.QDRANT_COLLECTION_NAME,
            payload={
                "is_active": bool(document_is_active),
                "source_is_active": effective_source_active,
            },
            points=_document_payload_filter(document_id),
            wait=True,
        )

    return len(rows)


async def ensure_collection(client: AsyncQdrantClient) -> None:
    collection_name = settings.QDRANT_COLLECTION_NAME
    collections = await client.get_collections()
    if any(collection.name == collection_name for collection in collections.collections):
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
    return first_line if " > " in first_line else None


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

    # SentenceTransformer.encode is synchronous and CPU-bound. Keep it off
    # the asyncio event loop so worker heartbeats and API tasks can progress.
    embeddings = await asyncio.to_thread(embedding_service.embed_documents, chunks)
    if len(embeddings) != len(chunks):
        raise ValueError("Embedding count does not match chunk count.")

    result = await db.execute(
        select(DocumentChunk).where(DocumentChunk.document_id == document_id)
    )
    existing_records = {record.chunk_index: record for record in result.scalars().all()}
    chunk_records = []
    for index in range(len(chunks)):
        record = existing_records.get(index)
        if record is None:
            record = DocumentChunk(document_id=document_id, chunk_index=index)
            db.add(record)
        if chunk_metadata is not None:
            metadata = chunk_metadata[index]
            record.start_seconds = metadata.get("start_seconds")
            record.end_seconds = metadata.get("end_seconds")
        chunk_records.append(record)

    stale_records = [
        record for index, record in existing_records.items() if index >= len(chunks)
    ]
    await db.flush()
    await db.commit()

    # Hold an exclusive lock on the document row and a shared lock on the
    # source row while writing vector payloads. Lifecycle deactivation obtains
    # exclusive locks, so it cannot be overtaken by an in-flight indexing upsert.
    document_result = await db.execute(
        select(Document)
        .where(Document.id == document_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    document = document_result.scalar_one_or_none()
    if document is None:
        raise ValueError(f"Document not found: {document_id}")
    # A confirmed auto-removal is cleared only after we have successfully
    # extracted fresh content and reached the indexing stage. Admin-disabled
    # documents have no removal_confirmed_at marker and remain inactive.
    if document.removal_confirmed_at is not None:
        document.is_active = True
        document.removal_confirmed_at = None
        document.missing_discovery_count = 0
        await db.flush()

    source_is_active = True
    if document.source_id is not None:
        source_result = await db.execute(
            select(Source)
            .where(Source.id == document.source_id)
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
        source = source_result.scalar_one_or_none()
        source_is_active = bool(source and source.is_active)
        if not source_is_active:
            raise SourceInactiveError(
                f"Source is inactive and cannot be indexed: {document.source_id}"
            )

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
        # New/updated points remain hidden until PostgreSQL commits and the
        # caller synchronizes the authoritative document flag below.
        "is_active": False,
        "source_is_active": source_is_active,
    }
    document_metadata = {
        key: value for key, value in document_metadata.items() if value is not None
    }

    points = []
    for record, chunk, embedding in zip(chunk_records, chunks, embeddings):
        payload = {**document_metadata, "chunk_index": record.chunk_index, "text": chunk}
        if record.start_seconds is not None:
            payload["start_seconds"] = record.start_seconds
        if record.end_seconds is not None:
            payload["end_seconds"] = record.end_seconds
        if document.media_type == "video" and record.start_seconds is not None:
            payload["timestamp_url"] = f"{document.source_uri}&t={int(record.start_seconds)}s"
        heading = _extract_section_heading(chunk)
        if heading:
            payload["section_heading"] = heading
        points.append(models.PointStruct(id=str(record.id), vector=embedding, payload=payload))

    await qdrant.upsert(collection_name=collection_name, points=points, wait=True)

    if stale_records:
        stale_point_ids = [str(record.id) for record in stale_records]
        await qdrant.delete(
            collection_name=collection_name,
            points_selector=models.PointIdsList(points=stale_point_ids),
            wait=True,
        )
        for record in stale_records:
            await db.delete(record)

    # Commit releases the shared lifecycle locks only after Qdrant has applied
    # the upsert/deletion. This keeps source/document status changes ordered.
    await db.commit()
    return len(points)


async def search_chunks(
    qdrant: AsyncQdrantClient,
    query: str,
    embedding_service: EmbeddingService,
    limit: int = 5,
) -> list[models.ScoredPoint]:
    query_embedding = await asyncio.to_thread(embedding_service.embed_query, query)
    response = await qdrant.query_points(
        collection_name=settings.QDRANT_COLLECTION_NAME,
        query=query_embedding,
        query_filter=active_document_filter(),
        limit=limit,
        with_payload=True,
    )
    return response.points
