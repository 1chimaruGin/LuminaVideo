"""A long upload cut into episodes — see `db.models.Split`.

A new table and nothing else, so it works on any existing data. The JSON columns default to
empty lists on the server too, so a row written by hand or by an older client is still valid.

Revision ID: c94f0638852f
Revises: a1fb89eb022e
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c94f0638852f"
down_revision: str | None = "a1fb89eb022e"
branch_labels = None
depends_on = None

_EMPTY = sa.text("'[]'::jsonb")


def upgrade() -> None:
    op.create_table(
        "splits",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("channel_id", sa.UUID(), nullable=False),
        sa.Column("source_asset_id", sa.UUID(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("state", sa.String(length=12), server_default="scanning", nullable=False),
        sa.Column("pauses", postgresql.JSONB(), server_default=_EMPTY, nullable=False),
        sa.Column("keyframes", postgresql.JSONB(), server_default=_EMPTY, nullable=False),
        sa.Column("episodes", postgresql.JSONB(), server_default=_EMPTY, nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(["channel_id"], ["channels.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source_asset_id"], ["assets.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_splits_channel_id", "splits", ["channel_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_splits_channel_id", table_name="splits")
    op.drop_table("splits")
