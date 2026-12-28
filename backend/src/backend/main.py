
import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware

from backend.config import get_settings
from backend.db.postgres import (
    check_postgres_connection,
    create_postgres_engine,
    create_session_factory,
)
from backend.db.qdrant import (
    check_qdrant_connection,
    create_qdrant_client,
)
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

configure_logging()


settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Create database clients during application startup
    postgres_engine = create_postgres_engine(settings)
    postgres_session_factory = create_session_factory(postgres_engine)
    qdrant_client = create_qdrant_client(settings)
    embedding_service = EmbeddingService()

    app.state.postgres_engine = postgres_engine
    app.state.postgres_session_factory = postgres_session_factory
    app.state.qdrant_client = qdrant_client
    app.state.embedding_service = embedding_service

    async def session_maintenance() -> None:
        while True:
            await asyncio.sleep(900)
            try:
                removed = await cleanup_expired_sessions(postgres_session_factory)
                if removed:
                    import logging
                    logging.getLogger(__name__).info("Removed %d expired browser sessions", removed)
            except Exception:
                import logging
                logging.getLogger(__name__).exception("Browser session cleanup failed")

    cleanup_task = asyncio.create_task(session_maintenance())
    try:
        yield
    finally:
        cleanup_task.cancel()
        try:
            await cleanup_task
        except asyncio.CancelledError:
            pass
        await postgres_engine.dispose()
        await qdrant_client.close()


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
)

app.include_router(
    universes_router,
    prefix=settings.API_PREFIX,
)

app.include_router(
    documents_router,
    prefix=settings.API_PREFIX,
)

app.include_router(
    ingestion_jobs_router,
    prefix=settings.API_PREFIX,
)

app.include_router(chat_router, prefix=settings.API_PREFIX)

app.include_router(
    conversations_router,
    prefix=settings.API_PREFIX,
)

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

    is_ready = all(
        status == "healthy"
        for status in dependencies.values()
    )

    response = {
        "status": "ready" if is_ready else "not_ready",
        "service": settings.APP_NAME,
        "dependencies": dependencies,
    }

    return JSONResponse(
        content=response,
        status_code=200 if is_ready else 503,
    )
