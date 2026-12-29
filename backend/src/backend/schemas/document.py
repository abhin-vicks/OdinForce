
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class DocumentCreate(BaseModel):
    universe_id: UUID | None = None
    source_id: UUID | None = None
    title: str
    source_type: str
    media_type: str
    source_uri: str | None = None
    original_filename: str | None = None
    content_type: str | None = None
    checksum: str | None = None


class DocumentResponse(BaseModel):
    id: UUID
    universe_id: UUID | None
    source_id: UUID | None = None
    title: str
    source_type: str
    media_type: str
    source_uri: str | None
    original_filename: str | None
    content_type: str | None
    checksum: str | None
    status: str
    is_active: bool
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class DocumentStatusUpdate(BaseModel):
    is_active: bool
