from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class ChatHistoryMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=6000)


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    retrieval_limit: int = Field(default=5, ge=1, le=10)
    conversation_history: list[ChatHistoryMessage] = Field(default_factory=list, max_length=10)


class ChatSource(BaseModel):
    chunk_id: UUID
    document_id: UUID
    chunk_index: int
    score: float
    text: str
    document_title: str | None = None
    source_uri: str | None = None
    media_type: str | None = None
    start_seconds: float | None = None
    end_seconds: float | None = None
    timestamp_url: str | None = None


class ChatResponse(BaseModel):
    answer: str
    sources: list[ChatSource]
