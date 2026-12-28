"""add video chunk timestamps

Revision ID: d6c8a4b0f921
Revises: 4cda322a4591
Create Date: 2026-12-28
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d6c8a4b0f921"
down_revision: Union[str, Sequence[str], None] = "4cda322a4591"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("document_chunks", sa.Column("start_seconds", sa.Float(), nullable=True))
    op.add_column("document_chunks", sa.Column("end_seconds", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("document_chunks", "end_seconds")
    op.drop_column("document_chunks", "start_seconds")
