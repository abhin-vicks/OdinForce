from sqlalchemy.ext.asyncio import AsyncSession
from qdrant_client import AsyncQdrantClient

from backend.models.source import Source
from backend.ingestion.embeddings import EmbeddingService
from backend.ingestion.sources.text import discover_text_files
from backend.services.documents import ingest_text_document


async def ingest_source(
    db: AsyncSession,
    qdrant: AsyncQdrantClient,
    source: Source,
    embedding_service: EmbeddingService,
) -> list[dict]:
    """
    Discover and ingest all documents belonging to a registered source.
    """

    if not source.is_active:
        raise ValueError(f"Source is inactive: {source.name}")

    if source.source_type != "text":
        raise ValueError(
            f"Unsupported source type: {source.source_type}"
        )

    if not source.base_uri:
        raise ValueError(
            f"Source has no configured location: {source.name}"
        )

    files = discover_text_files(source.base_uri)

    if not files:
        raise ValueError(
            f"No text files found for source: {source.name}"
        )

    results = []

    for file_path in files:
        result = await ingest_text_document(
            db=db,
            qdrant=qdrant,
            source=source,
            file_path=file_path,
            embedding_service=embedding_service,
        )
        results.append(result)

    return results
