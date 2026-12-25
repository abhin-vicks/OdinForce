
import asyncio
import logging

from backend.config import get_settings
from backend.db.postgres import (
    create_postgres_engine,
    create_session_factory,
)
from backend.db.qdrant import create_qdrant_client
from backend.ingestion.embeddings import EmbeddingService
from backend.services.vector_store import ensure_collection
from backend.worker.runner import run_worker


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)

logger = logging.getLogger(__name__)


async def main() -> None:
    settings = get_settings()

    postgres_engine = None
    qdrant_client = None

    try:
        postgres_engine = create_postgres_engine(settings)
        session_factory = create_session_factory(postgres_engine)

        qdrant_client = create_qdrant_client(settings)

        logger.info("Checking Qdrant collection...")
        await ensure_collection(qdrant_client)

        logger.info("Initializing embedding service...")
        embedding_service = EmbeddingService()

        logger.info("Starting OdinForce ingestion worker...")

        await run_worker(
            session_factory=session_factory,
            qdrant=qdrant_client,
            embedding_service=embedding_service,
        )

    finally:
        logger.info("Shutting down worker resources...")

        if qdrant_client is not None:
            await qdrant_client.close()

        if postgres_engine is not None:
            await postgres_engine.dispose()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Worker stopped by user.")
