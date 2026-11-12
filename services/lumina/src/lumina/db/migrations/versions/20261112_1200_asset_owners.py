"""Who may use a file: one row per (user, file) — issue #27.

A file has no owner column because the same bytes are one row however many people bring them
(the sha256 dedupe), so ownership is its own table. Written when someone uploads a file, and
filled in lazily for the files a user's projects, channel and series already point at
(`state.owners`), so it needs no backfill here.

Revision ID: d1a3c5e7f9b1
Revises: c9e1f3a5b7d9
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "d1a3c5e7f9b1"
down_revision: str | None = "c9e1f3a5b7d9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "asset_owners",
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "asset_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("assets.id", ondelete="CASCADE"),
            primary_key=True,
            index=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("asset_owners")
