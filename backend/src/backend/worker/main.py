import asyncio
import logging

from backend.config import get_settings
from backend.db.postgres import create_postgres_engine, create_session_factory
from backend.db.qdrant import create_qdrant_client
from backend.ingestion.embeddings import EmbeddingService
from backend.services.redis import create_redis_client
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
    redis_client = None

    try:
        postgres_engine = create_postgres_engine(settings)
        session_factory = create_session_factory(postgres_engine)
        qdrant_client = create_qdrant_client(settings)
        # Redis is a wake-up optimization, not the durable queue. Do not make
        # worker startup dependent on Redis availability.
        redis_client = create_redis_client(settings)

        logger.info("Checking Qdrant collection...")
        await ensure_collection(qdrant_client)

        logger.info("Initializing embedding service...")
        embedding_service = EmbeddingService()

        logger.info("Starting OdinForce ingestion worker...")
        await run_worker(
            session_factory=session_factory,
            qdrant=qdrant_client,
            embedding_service=embedding_service,
            redis_client=redis_client,
            settings=settings,
        )
    finally:
        logger.info("Shutting down worker resources...")
        if redis_client is not None:
            try:
                await redis_client.aclose()
            except Exception:
                logger.exception("Failed to close worker Redis client cleanly.")
        if qdrant_client is not None:
            try:
                await qdrant_client.close()
            except Exception:
                logger.exception("Failed to close worker Qdrant client cleanly.")
        if postgres_engine is not None:
            try:
                await postgres_engine.dispose()
            except Exception:
                logger.exception("Failed to dispose worker PostgreSQL engine cleanly.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Worker stopped by user.")
