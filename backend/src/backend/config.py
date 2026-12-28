
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parents[3]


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

    # Local video transcription (faster-whisper CPU int8).
    VIDEO_WHISPER_MODEL_SIZE: str = "small"

    # LiteLLM completion parameters.
    # These are JSON objects configured through the environment.
    LLM_COMPLETION_PARAMS: dict[str, Any] = Field(
        default_factory=dict,
    )

    # Additional parameters for query rewriting.
    # These override matching keys in LLM_COMPLETION_PARAMS.
    LLM_QUERY_REWRITE_PARAMS: dict[str, Any] = Field(
        default_factory=dict,
    )

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
