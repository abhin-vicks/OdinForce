import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from backend.models.base import Base


class SourceSyncRun(Base):
    """Audit record for one source-discovery/synchronization attempt.

    In C1, a successful run means discovery completed and page jobs were
    durably enqueued. C2 will extend reconciliation to finalize document-level
    counts after those page jobs complete.
    """

    __table_args__ = (
        Index("ix_source_sync_runs_source_started", "source_id", "started_at"),
    )

    __tablename__ = "source_sync_runs"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sources.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    status: Mapped[str] = mapped_column(
        String(30), default="running", server_default="running", nullable=False
    )
    discovery_complete: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    discovered_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    queued_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    already_queued_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    new_count: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    changed_count: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    unchanged_count: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    removed_count: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    failed_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
