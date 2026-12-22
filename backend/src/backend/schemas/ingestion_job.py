
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class IngestionJobCreate(BaseModel):
    source_id: UUID


class IngestionJobResponse(BaseModel):
    id: UUID
    source_id: UUID
    status: str
    started_at: datetime | None
    completed_at: datetime | None
    error_message: str | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
