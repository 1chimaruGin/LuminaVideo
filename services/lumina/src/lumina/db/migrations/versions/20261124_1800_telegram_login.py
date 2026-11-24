"""Sign in with Telegram: accounts without an email, and the half-finished sign-ins.

Revision ID: a4d6f8b0c2e4
Revises: f3c5e7a9b1d3
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a4d6f8b0c2e4"
down_revision: str | None = "f3c5e7a9b1d3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("users", "email", existing_type=sa.String(320), nullable=True)
    op.create_table(
        "telegram_logins",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.func.gen_random_uuid(),
        ),
        sa.Column("code", sa.String(48), nullable=False, unique=True),
        sa.Column("secret_hash", sa.String(64), nullable=False),
        sa.Column(
            "link_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
        ),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("telegram_id", sa.BigInteger()),
        sa.Column("telegram_name", sa.String(160)),
        sa.Column("message_id", sa.BigInteger()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )


def downgrade() -> None:
    op.drop_table("telegram_logins")
    #: Fails while an account made with Telegram exists — on purpose: there is no address to
    #: give it.
    op.alter_column("users", "email", existing_type=sa.String(320), nullable=False)
