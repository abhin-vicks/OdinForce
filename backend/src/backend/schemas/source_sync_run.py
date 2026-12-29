from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class SourceSyncRunResponse(BaseModel):
    id: UUID
    source_id: UUID
    started_at: datetime
    completed_at: datetime | None
    status: str
    discovery_complete: bool
    discovered_count: int
    queued_count: int
    already_queued_count: int
    new_count: int | None
    changed_count: int | None
    unchanged_count: int | None
    removed_count: int | None
    failed_count: int
    error_message: str | None

    model_config = ConfigDict(from_attributes=True)
