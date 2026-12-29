from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class SourceCreate(BaseModel):
    name: str
    source_type: str
    base_uri: str | None = None
    description: str | None = None
    sync_interval_seconds: int | None = Field(default=None, ge=60)


class SourceResponse(BaseModel):
    id: UUID
    name: str
    source_type: str
    base_uri: str | None
    description: str | None
    is_active: bool
    sync_interval_seconds: int
    last_checked_at: datetime | None
    last_successful_sync_at: datetime | None
    next_sync_at: datetime
    consecutive_failures: int
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class SourceStatusUpdate(BaseModel):
    is_active: bool


class SourceScheduleUpdate(BaseModel):
    sync_interval_seconds: int = Field(ge=60)
