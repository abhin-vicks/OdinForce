"""enforce account-only saved chats and harden browser sessions

Revision ID: 20261228_secure_guest
Revises: 20261228_auth_owner
Create Date: 2026-12-28
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "20261228_secure_guest"
down_revision: Union[str, Sequence[str], None] = "20261228_auth_owner"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Guest transcripts were never meant to be durable. Remove any legacy guest
    # or unowned conversations before requiring every saved chat to have an owner.
    op.execute(
        sa.text(
            "DELETE FROM conversations "
            "WHERE owner_id IS NULL OR owner_id IN "
            "(SELECT id FROM users WHERE is_guest = TRUE)"
        )
    )

    # Force existing browsers to establish a fresh, session-bound CSRF token.
    # Account records and their owned conversations are preserved; users sign in again.
    op.execute(sa.text("DELETE FROM auth_sessions"))
    op.execute(sa.text("DELETE FROM users WHERE is_guest = TRUE"))

    op.add_column(
        "auth_sessions",
        sa.Column("csrf_token_hash", sa.String(length=64), nullable=False),
    )
    op.add_column(
        "auth_sessions",
        sa.Column("absolute_expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.add_column(
        "auth_sessions",
        sa.Column("last_seen_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.add_column(
        "auth_sessions",
        sa.Column("remember_me", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.create_index("ix_auth_sessions_absolute_expires_at", "auth_sessions", ["absolute_expires_at"])

    op.drop_constraint("fk_conversations_owner_id_users", "conversations", type_="foreignkey")
    op.alter_column("conversations", "owner_id", existing_type=postgresql.UUID(as_uuid=True), nullable=False)
    op.create_foreign_key(
        "fk_conversations_owner_id_users",
        "conversations",
        "users",
        ["owner_id"],
        ["id"],
        ondelete="CASCADE",
    )


def downgrade() -> None:
    op.drop_constraint("fk_conversations_owner_id_users", "conversations", type_="foreignkey")
    op.alter_column("conversations", "owner_id", existing_type=postgresql.UUID(as_uuid=True), nullable=True)
    op.create_foreign_key(
        "fk_conversations_owner_id_users",
        "conversations",
        "users",
        ["owner_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.drop_index("ix_auth_sessions_absolute_expires_at", table_name="auth_sessions")
    op.drop_column("auth_sessions", "remember_me")
    op.drop_column("auth_sessions", "last_seen_at")
    op.drop_column("auth_sessions", "absolute_expires_at")
    op.drop_column("auth_sessions", "csrf_token_hash")
