
from uuid import UUID

from qdrant_client import AsyncQdrantClient, models
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.config import get_settings
from backend.ingestion.embeddings import EmbeddingService
from backend.models.chunk import DocumentChunk


settings = get_settings()


async def ensure_collection(client: AsyncQdrantClient) -> None:
    collection_name = settings.QDRANT_COLLECTION_NAME

    collections = await client.get_collections()

    collection_exists = any(
        collection.name == collection_name
        for collection in collections.collections
    )

    if collection_exists:
        return

    await client.create_collection(
        collection_name=collection_name,
        vectors_config=models.VectorParams(
            size=settings.EMBEDDING_DIMENSION,
            distance=models.Distance.COSINE,
        ),
    )


async def index_document_chunks(
    db: AsyncSession,
    qdrant: AsyncQdrantClient,
    document_id: UUID,
    chunks: list[str],
    embedding_service: EmbeddingService,
) -> int:
    if not chunks:
        return 0

    collection_name = settings.QDRANT_COLLECTION_NAME

    embeddings = embedding_service.embed_documents(chunks)

    if len(embeddings) != len(chunks):
        raise ValueError("Embedding count does not match chunk count")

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

        chunk_records.append(record)

    stale_records = [
        record
        for index, record in existing_records.items()
        if index >= len(chunks)
    ]

    # Generate UUIDs for new chunk records and persist them.
    await db.flush()
    await db.commit()

    # Upsert current chunks into Qdrant.
    points = [
        models.PointStruct(
            id=str(record.id),
            vector=embedding,
            payload={
                "document_id": str(document_id),
                "chunk_index": record.chunk_index,
                "text": chunk_text,
            },
        )
        for record, chunk_text, embedding in zip(
            chunk_records,
            chunks,
            embeddings,
        )
    ]

    await qdrant.upsert(
        collection_name=collection_name,
        points=points,
        wait=True,
    )

    # Remove obsolete vectors from Qdrant first.
    if stale_records:
        stale_point_ids = [
            str(record.id) for record in stale_records
        ]

        await qdrant.delete(
            collection_name=collection_name,
            points_selector=models.PointIdsList(
                points=stale_point_ids
            ),
            wait=True,
        )

        # Only delete PostgreSQL records after Qdrant succeeds.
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
