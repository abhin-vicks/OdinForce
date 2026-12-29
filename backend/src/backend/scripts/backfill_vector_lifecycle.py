"""Backfill active-state fields on existing Qdrant points without re-embedding."""

import argparse
import asyncio

from sqlalchemy import func, select

from backend.config import get_settings
from backend.db.postgres import create_postgres_engine, create_session_factory
from backend.db.qdrant import create_qdrant_client
from backend.models.chunk import DocumentChunk
from backend.models.document import Document
from backend.services.vector_store import backfill_document_lifecycle_payloads


async def run(*, apply: bool) -> None:
    settings = get_settings()
    engine = create_postgres_engine(settings)
    qdrant = create_qdrant_client(settings)
    session_factory = create_session_factory(engine)

    try:
        collections = await qdrant.get_collections()
        if not any(
            item.name == settings.QDRANT_COLLECTION_NAME
            for item in collections.collections
        ):
            raise RuntimeError(
                f"Qdrant collection does not exist: {settings.QDRANT_COLLECTION_NAME}"
            )

        async with session_factory() as session:
            document_count = await session.scalar(
                select(func.count()).select_from(Document)
            )
            chunk_count = await session.scalar(
                select(func.count()).select_from(DocumentChunk)
            )
            point_count = (
                await qdrant.count(
                    collection_name=settings.QDRANT_COLLECTION_NAME,
                    exact=True,
                )
            ).count

            print(f"PostgreSQL documents: {document_count}")
            print(f"PostgreSQL chunks: {chunk_count}")
            print(f"Qdrant points before: {point_count}")
            print(
                "Operation: "
                + (
                    "APPLY lifecycle payload backfill"
                    if apply
                    else "DRY RUN (no Qdrant changes)"
                )
            )

            if not apply:
                print("Re-run with --apply to write the payload flags.")
                return

            processed = await backfill_document_lifecycle_payloads(session, qdrant)
            point_count_after = (
                await qdrant.count(
                    collection_name=settings.QDRANT_COLLECTION_NAME,
                    exact=True,
                )
            ).count
            print(f"Documents processed: {processed}")
            print(f"Qdrant points after: {point_count_after}")
            if point_count_after != point_count:
                raise RuntimeError(
                    "Qdrant point count changed during payload backfill; investigate before enabling lifecycle filters."
                )
            print("Backfill complete. Vectors and point IDs were not changed.")
    finally:
        await qdrant.close()
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Synchronize Qdrant is_active/source_is_active payloads from PostgreSQL. "
            "The default mode is a dry run."
        )
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="write lifecycle payload fields; without this flag, make no changes",
    )
    args = parser.parse_args()
    asyncio.run(run(apply=args.apply))


if __name__ == "__main__":
    main()
