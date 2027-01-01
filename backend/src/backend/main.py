import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.config import get_settings
from backend.db.postgres import (
    check_postgres_connection,
    create_postgres_engine,
    create_session_factory,
)
from backend.db.qdrant import check_qdrant_connection, create_qdrant_client
from backend.api.universes import router as universes_router
from backend.api.documents import router as documents_router
from backend.api.sources import router as sources_router
from backend.api.ingestion_jobs import router as ingestion_jobs_router
from backend.api.chat import router as chat_router
from backend.ingestion.embeddings import EmbeddingService
from backend.api.conversations import router as conversations_router
from backend.api.auth import router as auth_router
from backend.logging_config import configure_logging
from backend.services.auth import cleanup_expired_sessions
from backend.services.rate_limiter import RateLimiter
from backend.services.redis import check_redis_connection, create_redis_client
from backend.observability.tracing import flush_langfuse

configure_logging()

settings = get_settings()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    postgres_engine = None
    qdrant_client = None
    redis_client = None
    cleanup_task = None

    try:
        postgres_engine = create_postgres_engine(settings)
        qdrant_client = create_qdrant_client(settings)
        redis_client = create_redis_client(settings)
        postgres_session_factory = create_session_factory(postgres_engine)

        app.state.postgres_engine = postgres_engine
        app.state.postgres_session_factory = postgres_session_factory
        app.state.qdrant_client = qdrant_client
        app.state.redis = redis_client
        app.state.rate_limiter = RateLimiter(
            redis_client=redis_client,
            hmac_secret=settings.RATE_LIMIT_HMAC_SECRET,
            environment=settings.ENVIRONMENT,
        )
        app.state.embedding_service = EmbeddingService()

        async def session_maintenance() -> None:
            while True:
                await asyncio.sleep(900)
                try:
                    removed = await cleanup_expired_sessions(postgres_session_factory)
                    if removed:
                        logger.info("Removed %d expired browser sessions", removed)
                except Exception:
                    logger.exception("Browser session cleanup failed")

        cleanup_task = asyncio.create_task(session_maintenance())
        yield
    finally:
        if cleanup_task is not None:
            cleanup_task.cancel()
            try:
                await cleanup_task
            except asyncio.CancelledError:
                pass
        if redis_client is not None:
            await redis_client.aclose()
        if postgres_engine is not None:
            await postgres_engine.dispose()
        if qdrant_client is not None:
            await qdrant_client.close()
        flush_langfuse()

app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="Marvel + DC Universe Intelligence Platform",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in settings.CORS_ALLOWED_ORIGINS.split(',') if origin.strip()],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "X-CSRF-Token", "X-Admin-API-Key", "Accept"],
    expose_headers=["Retry-After"],
)

app.include_router(universes_router, prefix=settings.API_PREFIX)
app.include_router(documents_router, prefix=settings.API_PREFIX)
app.include_router(ingestion_jobs_router, prefix=settings.API_PREFIX)
app.include_router(chat_router, prefix=settings.API_PREFIX)
app.include_router(conversations_router, prefix=settings.API_PREFIX)
app.include_router(auth_router, prefix=settings.API_PREFIX)
app.include_router(sources_router, prefix=settings.API_PREFIX)


@app.get("/health")
async def health_check():
    return {
        "status": "healthy",
        "service": settings.APP_NAME,
        "environment": settings.ENVIRONMENT,
    }


@app.get("/health/live")
async def liveness_check():
    return {"status": "alive"}


@app.get("/health/ready")
async def readiness_check():
    dependencies = {}

    try:
        await check_postgres_connection(app.state.postgres_engine)
        dependencies["postgres"] = "healthy"
    except Exception:
        dependencies["postgres"] = "unhealthy"

    try:
        await check_qdrant_connection(app.state.qdrant_client)
        dependencies["qdrant"] = "healthy"
    except Exception:
        dependencies["qdrant"] = "unhealthy"

    try:
        await check_redis_connection(app.state.redis)
        dependencies["redis"] = "healthy"
    except Exception:
        dependencies["redis"] = "unhealthy"

    is_ready = all(status == "healthy" for status in dependencies.values())
    response = {
        "status": "ready" if is_ready else "not_ready",
        "service": settings.APP_NAME,
        "dependencies": dependencies,
    }
    return JSONResponse(content=response, status_code=200 if is_ready else 503)
