from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parents[3]

_LOCAL_REDIS_PASSWORD = "odinforce-local-redis-password"
_LOCAL_RATE_LIMIT_SECRET = "odinforce-local-rate-limit-secret-change-before-production"


class Settings(BaseSettings):
    # Application
    APP_NAME: str = "OdinForce API"
    APP_VERSION: str = "0.1.0"
    ENVIRONMENT: str = "development"
    API_PREFIX: str = "/api/v1"
    CORS_ALLOWED_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"
    AUTH_GUEST_IDLE_MINUTES: int = Field(default=30, gt=0)
    AUTH_GUEST_MAX_HOURS: int = Field(default=12, gt=0)
    AUTH_USER_IDLE_HOURS: int = Field(default=12, gt=0)
    AUTH_USER_REMEMBER_IDLE_DAYS: int = Field(default=7, gt=0)
    AUTH_USER_MAX_DAYS: int = Field(default=30, gt=0)
    ADMIN_API_KEY: str | None = Field(default=None, min_length=32)
    AUTH_COOKIE_SECURE: bool | None = None
    AUTH_COOKIE_SAMESITE: str = "lax"

    # PostgreSQL
    POSTGRES_HOST: str = "localhost"
    POSTGRES_PORT: int = 5432
    POSTGRES_DB: str
    POSTGRES_USER: str
    POSTGRES_PASSWORD: str

    # Redis
    REDIS_HOST: str = "localhost"
    REDIS_PORT: int = Field(default=6379, ge=1, le=65535)
    REDIS_DB: int = Field(default=0, ge=0)
    REDIS_PASSWORD: str = Field(default=_LOCAL_REDIS_PASSWORD, min_length=16)
    REDIS_SOCKET_TIMEOUT_SECONDS: float = Field(default=2.0, gt=0)
    RATE_LIMIT_HMAC_SECRET: str = Field(
        default=_LOCAL_RATE_LIMIT_SECRET,
        min_length=32,
    )

    # Worker coordination. PostgreSQL is still the durable job queue;
    # Redis Pub/Sub only wakes workers that may have work to claim.
    INGESTION_JOBS_CHANNEL: str = "ingestion:jobs:available"
    WORKER_POLL_INTERVAL_SECONDS: int = Field(default=30, ge=1)
    WORKER_RECOVERY_INTERVAL_SECONDS: int = Field(default=60, ge=1)
    WORKER_HEARTBEAT_INTERVAL_SECONDS: int = Field(default=30, ge=1)
    WORKER_STALE_JOB_THRESHOLD_SECONDS: int = Field(default=120, ge=1)
    WORKER_REDIS_RECONNECT_INTERVAL_SECONDS: int = Field(default=5, ge=1)
    WORKER_SOURCE_SCHEDULER_INTERVAL_SECONDS: int = Field(default=60, ge=1)
    WORKER_SOURCE_SCHEDULER_BATCH_SIZE: int = Field(default=25, ge=1, le=500)
    SOURCE_SYNC_FAILURE_BACKOFF_BASE_SECONDS: int = Field(default=300, ge=1)
    SOURCE_SYNC_FAILURE_BACKOFF_MAX_SECONDS: int = Field(default=21600, ge=1)

    # Qdrant
    QDRANT_HOST: str = "localhost"
    QDRANT_PORT: int = 6333
    QDRANT_API_KEY: str
    QDRANT_COLLECTION_NAME: str = "odinforce_chunks"
    EMBEDDING_DIMENSION: int = 384

    # LLM configuration
    LLM_MODEL: str = "ollama_chat/qwen3:4b"
    LLM_API_KEY: str | None = None
    LLM_API_BASE: str | None = None

    # Generation limits
    LLM_MAX_TOKENS: int = 2048
    LLM_QUERY_REWRITE_MAX_TOKENS: int = 128
    LLM_TIMEOUT_SECONDS: float = 120.0
    LLM_NUM_RETRIES: int = 2
    LLM_CONCURRENCY_GLOBAL: int = Field(default=2, ge=1)
    LLM_CONCURRENCY_GUEST: int = Field(default=1, ge=1)
    LLM_CONCURRENCY_ACCOUNT: int = Field(default=2, ge=1)
    LLM_CONCURRENCY_LEASE_SECONDS: int = Field(default=420, ge=60)

    # Local video transcription
    VIDEO_WHISPER_MODEL_SIZE: str = "small"

    # LiteLLM completion parameters
    LLM_COMPLETION_PARAMS: dict[str, Any] = Field(default_factory=dict)
    LLM_QUERY_REWRITE_PARAMS: dict[str, Any] = Field(default_factory=dict)

    # Observability. Langfuse remains disabled until explicitly configured.
    LANGFUSE_ENABLED: bool = False
    LANGFUSE_PUBLIC_KEY: str | None = None
    LANGFUSE_SECRET_KEY: str | None = None
    LANGFUSE_BASE_URL: str = "https://cloud.langfuse.com"
    LANGFUSE_CAPTURE_CONTENT: bool = False
    LANGFUSE_CAPTURE_ANSWER: bool = False

    # RAG safety controls.
    RAG_BLOCK_PROMPT_INJECTION: bool = True
    RAG_REQUIRE_CITATIONS: bool = True

    # Retrieval quality improvements. Query expansion uses the configured
    # LLM; cross-encoder reranking runs locally on CPU after Qdrant retrieval.
    RAG_QUERY_EXPANSION_ENABLED: bool = True
    RAG_QUERY_EXPANSION_COUNT: int = Field(default=2, ge=1, le=3)
    RAG_RERANKER_ENABLED: bool = True
    RAG_RERANKER_MODEL: str = "cross-encoder/ms-marco-MiniLM-L6-v2"
    RAG_RERANK_CANDIDATE_MULTIPLIER: int = Field(default=3, ge=1, le=10)

    # Ragas evaluator configuration (evaluation extra only).
    RAGAS_LLM_MODEL: str | None = None
    RAGAS_LLM_API_BASE: str | None = None
    RAGAS_LLM_API_KEY: str | None = None
    RAGAS_EMBEDDING_MODEL: str = "sentence-transformers/all-MiniLM-L6-v2"

    @model_validator(mode="after")
    def validate_production_secrets_and_worker_timings(self):
        if self.ENVIRONMENT.lower() == "production":
            if self.REDIS_PASSWORD == _LOCAL_REDIS_PASSWORD or self.REDIS_PASSWORD.lower().startswith(("replace-", "change-me")):
                raise ValueError("Set a unique REDIS_PASSWORD in production.")
            if self.RATE_LIMIT_HMAC_SECRET == _LOCAL_RATE_LIMIT_SECRET or self.RATE_LIMIT_HMAC_SECRET.lower().startswith(("replace-", "change-me")):
                raise ValueError("Set a unique RATE_LIMIT_HMAC_SECRET in production.")
        if self.WORKER_STALE_JOB_THRESHOLD_SECONDS <= 2 * self.WORKER_HEARTBEAT_INTERVAL_SECONDS:
            raise ValueError(
                "WORKER_STALE_JOB_THRESHOLD_SECONDS must be greater than "
                "twice WORKER_HEARTBEAT_INTERVAL_SECONDS."
            )
        return self

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
