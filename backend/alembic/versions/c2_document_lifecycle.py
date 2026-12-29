"""add document lifecycle and source sync page reconciliation"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "c2_document_lifecycle"
down_revision: Union[str, Sequence[str], None] = "c1_source_lifecycle"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "documents",
        sa.Column("source_discovery_uri", sa.String(length=2048), nullable=True),
    )
    op.add_column(
        "documents",
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
    )
    op.add_column(
        "documents", sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "documents", sa.Column("last_ingested_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("documents", sa.Column("etag", sa.String(length=512), nullable=True))
    op.add_column("documents", sa.Column("last_modified", sa.String(length=255), nullable=True))
    op.add_column(
        "documents",
        sa.Column("missing_discovery_count", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "documents", sa.Column("removal_confirmed_at", sa.DateTime(timezone=True), nullable=True)
    )
    # Before C2, source_uri was the only persisted URL for indexed documents.
    # Use it as the initial discovery key; subsequent syncs retain requested URLs.
    op.execute(
        sa.text(
            "UPDATE documents SET source_discovery_uri = source_uri "
            "WHERE source_discovery_uri IS NULL AND source_uri IS NOT NULL"
        )
    )
    op.execute(
        sa.text(
            "UPDATE documents SET last_seen_at = updated_at, "
            "last_ingested_at = CASE WHEN status = 'indexed' THEN updated_at ELSE NULL END"
        )
    )
    op.create_index(
        "ix_documents_source_discovery_uri",
        "documents",
        ["source_id", "source_discovery_uri"],
    )

    op.add_column(
        "source_sync_runs",
        sa.Column("discovery_complete", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )

    op.create_table(
        "source_sync_run_pages",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("source_sync_run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("source_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("ingestion_job_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("document_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("discovered_url", sa.String(length=2048), nullable=False),
        sa.Column("job_created", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="queued", nullable=False),
        sa.Column("outcome", sa.String(length=30), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["source_sync_run_id"], ["source_sync_runs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source_id"], ["sources.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["ingestion_job_id"], ["ingestion_jobs.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("source_sync_run_id", "discovered_url", name="uq_source_sync_run_page_url"),
    )
    op.create_index(
        "ix_source_sync_run_pages_run_status",
        "source_sync_run_pages",
        ["source_sync_run_id", "status"],
    )
    op.create_index(
        "ix_source_sync_run_pages_ingestion_job_id",
        "source_sync_run_pages",
        ["ingestion_job_id"],
    )
    op.create_index(
        "ix_source_sync_run_pages_document_id",
        "source_sync_run_pages",
        ["document_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_source_sync_run_pages_document_id", table_name="source_sync_run_pages")
    op.drop_index("ix_source_sync_run_pages_ingestion_job_id", table_name="source_sync_run_pages")
    op.drop_index("ix_source_sync_run_pages_run_status", table_name="source_sync_run_pages")
    op.drop_table("source_sync_run_pages")
    op.drop_column("source_sync_runs", "discovery_complete")
    op.drop_index("ix_documents_source_discovery_uri", table_name="documents")
    op.drop_column("documents", "removal_confirmed_at")
    op.drop_column("documents", "missing_discovery_count")
    op.drop_column("documents", "last_modified")
    op.drop_column("documents", "etag")
    op.drop_column("documents", "last_ingested_at")
    op.drop_column("documents", "last_seen_at")
    op.drop_column("documents", "is_active")
    op.drop_column("documents", "source_discovery_uri")
