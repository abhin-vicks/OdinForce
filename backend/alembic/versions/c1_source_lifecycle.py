"""add source scheduling and synchronization run history

Revision ID: c1_source_lifecycle
Revises: 20261228_secure_guest
Create Date: 2026-12-29
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "c1_source_lifecycle"
down_revision: Union[str, Sequence[str], None] = "20261228_secure_guest"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "sources",
        sa.Column("sync_interval_seconds", sa.Integer(), server_default="86400", nullable=False),
    )
    op.add_column(
        "sources", sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "sources",
        sa.Column("last_successful_sync_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "sources", sa.Column("next_sync_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "sources",
        sa.Column("consecutive_failures", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column("sources", sa.Column("last_error", sa.Text(), nullable=True))

    # Do not trigger a catalogue-wide sync immediately after deployment.
    op.execute(
        sa.text(
            "UPDATE sources SET "
            "sync_interval_seconds = CASE "
            "WHEN source_type = 'mediawiki' THEN 43200 ELSE 86400 END, "
            "next_sync_at = now() + (CASE "
            "WHEN source_type = 'mediawiki' THEN 43200 ELSE 86400 END) "
            "* INTERVAL '1 second'"
        )
    )
    op.alter_column(
        "sources", "next_sync_at", existing_type=sa.DateTime(timezone=True), nullable=False
    )
    op.create_index(
        "ix_sources_active_next_sync_at", "sources", ["is_active", "next_sync_at"]
    )

    op.create_table(
        "source_sync_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("source_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=30), server_default="running", nullable=False),
        sa.Column("discovered_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("queued_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("already_queued_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("new_count", sa.Integer(), nullable=True),
        sa.Column("changed_count", sa.Integer(), nullable=True),
        sa.Column("unchanged_count", sa.Integer(), nullable=True),
        sa.Column("removed_count", sa.Integer(), nullable=True),
        sa.Column("failed_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["source_id"], ["sources.id"], ondelete="RESTRICT"),
    )
    op.create_index("ix_source_sync_runs_source_id", "source_sync_runs", ["source_id"])
    op.create_index(
        "ix_source_sync_runs_source_started",
        "source_sync_runs",
        ["source_id", "started_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_source_sync_runs_source_started", table_name="source_sync_runs")
    op.drop_index("ix_source_sync_runs_source_id", table_name="source_sync_runs")
    op.drop_table("source_sync_runs")
    op.drop_index("ix_sources_active_next_sync_at", table_name="sources")
    op.drop_column("sources", "last_error")
    op.drop_column("sources", "consecutive_failures")
    op.drop_column("sources", "next_sync_at")
    op.drop_column("sources", "last_successful_sync_at")
    op.drop_column("sources", "last_checked_at")
    op.drop_column("sources", "sync_interval_seconds")
