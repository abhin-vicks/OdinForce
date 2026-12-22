
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class SourceCreate(BaseModel):
    name: str
    source_type: str
    base_uri: str | None = None
    description: str | None = None


class SourceResponse(BaseModel):
    id: UUID
    name: str
    source_type: str
    base_uri: str | None
    description: str | None
    is_active: bool
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

class SourceStatusUpdate(BaseModel):
    is_active: bool
