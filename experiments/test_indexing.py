
import asyncio

from qdrant_client import models
from sqlalchemy import delete, select

from backend.config import get_settings
from backend.db.postgres import (
    create_postgres_engine,
    create_session_factory,
)
from backend.db.qdrant import create_qdrant_client
from backend.ingestion.embeddings import EmbeddingService
from backend.ingestion.pipeline import ingest_text_file
from backend.models.document import Document
from backend.models.chunk import DocumentChunk
from backend.services.vector_store import (
    ensure_collection,
    index_document_chunks,
    search_chunks
)

from backend.services.rag import answer_question


async def main():
    settings = get_settings()

    engine = create_postgres_engine(settings)
    session_factory = create_session_factory(engine)
    qdrant = create_qdrant_client(settings)

    document_id = None
    embedding_service = EmbeddingService()

    try:
        await ensure_collection(qdrant)

        # Prepare document content.
        chunks = ingest_text_file(
            "../data/raw/spider-man-overview.txt",
            chunk_size=30,
            chunk_overlap=5,
        )

        print(f"Extracted chunks: {len(chunks)}")

        # Create a document record.
        async with session_factory() as db:
            document = Document(
                title="Spider-Man Integration Test",
                source_type="file",
                media_type="text",
                original_filename="spider-man-overview.txt",
                status="processing",
            )

            db.add(document)
            await db.commit()

            document_id = document.id

        # Index the chunks.
        async with session_factory() as db:
            indexed_count = await index_document_chunks(
                db=db,
                qdrant=qdrant,
                document_id=document_id,
                chunks=chunks,
                embedding_service=embedding_service,
            )

            print(f"Indexed chunks: {indexed_count}")

            # Verify PostgreSQL records.
            result = await db.execute(
                select(DocumentChunk).where(
                    DocumentChunk.document_id == document_id
                )
            )
            records = result.scalars().all()

            print(f"PostgreSQL chunk records: {len(records)}")

            point_ids = [str(record.id) for record in records]

            # Verify Qdrant points.
            points = await qdrant.retrieve(
                collection_name=settings.QDRANT_COLLECTION_NAME,
                ids=point_ids,
                with_payload=True,
                with_vectors=True,
            )

            print(f"Qdrant points: {len(points)}")

            assert len(records) == len(chunks)
            assert len(points) == len(chunks)

            assert {str(point.id) for point in points} == set(point_ids)

            print("PostgreSQL and Qdrant UUIDs match.")

            # Run indexing again to verify idempotency.
            second_count = await index_document_chunks(
                db=db,
                qdrant=qdrant,
                document_id=document_id,
                chunks=chunks,
                embedding_service=embedding_service,
            )

            result = await db.execute(
                select(DocumentChunk).where(
                    DocumentChunk.document_id == document_id
                )
            )
            records_after_retry = result.scalars().all()

            print(f"Chunks indexed on retry: {second_count}")
            print(f"PostgreSQL records after retry: {len(records_after_retry)}")

            assert len(records_after_retry) == len(chunks)
            assert second_count == len(chunks)

            print("Idempotency check passed.")

            # Test semantic retrieval.
            query = "Who is Spider-Man?"

            search_results = await search_chunks(
                qdrant=qdrant,
                query=query,
                embedding_service=embedding_service,
                limit=3,
            )

            print(f"\nQuery: {query}")
            print(f"Retrieved chunks: {len(search_results)}")

            for index, point in enumerate(search_results, start=1):
                print(f"\nResult {index}")
                print(f"Score: {point.score:.4f}")
                print(f"Chunk index: {point.payload['chunk_index']}")
                print(f"Text: {point.payload['text']}")

            assert len(search_results) == 3
            assert all(point.payload["text"] for point in search_results)

            print("\nRetrieval test passed.")

            # Test end-to-end RAG.
            print("\nTesting complete RAG pipeline...")

            rag_result = await answer_question(
                qdrant=qdrant,
                question="Who is Spider-Man?",
                embedding_service=embedding_service,
                retrieval_limit=3,
            )

            print("\nGenerated Answer:")
            print(rag_result["answer"])

            print("\nRetrieved Sources:")

            for source in rag_result["sources"]:
                print(
                    f"Chunk {source['chunk_index']} "
                    f"(score: {source['score']:.4f})"
                )
                print(source["text"])

            assert rag_result["answer"]
            assert len(rag_result["sources"]) > 0

            print("\nEnd-to-end RAG test passed.")

    finally:
        # Remove test vectors from Qdrant.
        if document_id is not None:
            await qdrant.delete(
                collection_name=settings.QDRANT_COLLECTION_NAME,
                points_selector=models.FilterSelector(
                    filter=models.Filter(
                        must=[
                            models.FieldCondition(
                                key="document_id",
                                match=models.MatchValue(
                                    value=str(document_id)
                                ),
                            )
                        ]
                    )
                ),
                wait=True,
            )

            # Delete the test document and its chunk records.
            async with session_factory() as db:
                await db.execute(
                    delete(Document).where(Document.id == document_id)
                )
                await db.commit()

        await qdrant.close()
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
