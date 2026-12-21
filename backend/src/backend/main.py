
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from backend.config import get_settings
from backend.db.postgres import (
    check_postgres_connection,
    create_postgres_engine,
)
from backend.db.qdrant import (
    check_qdrant_connection,
    create_qdrant_client,
)


settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Create database clients during application startup
    postgres_engine = create_postgres_engine(settings)
    qdrant_client = create_qdrant_client(settings)

    app.state.postgres_engine = postgres_engine
    app.state.qdrant_client = qdrant_client

    try:
        yield
    finally:
        # Clean up resources during application shutdown
        await postgres_engine.dispose()
        await qdrant_client.close()


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="AI-powered Support Intelligence Platform",
    lifespan=lifespan,
)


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
