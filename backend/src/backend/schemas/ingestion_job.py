from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class IngestionJobCreate(BaseModel):
    source_id: UUID


class IngestionJobResponse(BaseModel):
    id: UUID
    source_id: UUID
    job_type: str
    target_url: str | None
    status: str
    attempt_count: int
    started_at: datetime | None
    completed_at: datetime | None
    error_message: str | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)