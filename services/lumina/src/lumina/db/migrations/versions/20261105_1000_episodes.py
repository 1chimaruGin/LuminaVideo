"""Series episodes: a format's episode, made in checked steps.

Revision ID: c3e5a7b9d1f2
Revises: a1fb89eb022e
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c3e5a7b9d1f2"
down_revision: str | None = "a1fb89eb022e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "episodes",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "channel_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("channels.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("format", sa.String(length=24), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("topic", sa.Text(), nullable=False),
        sa.Column("language", sa.String(length=16), nullable=False, server_default="en"),
        sa.Column("subtitles", sa.String(length=16), nullable=True),
        sa.Column("voice", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("state", sa.String(length=16), nullable=False, server_default="researching"),
        sa.Column("facts", sa.Text(), nullable=False, server_default=""),
        sa.Column("sources", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("film", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("files", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("timing", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("video_asset_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("assets.id")),
        sa.Column("problem", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_episodes_channel_id", "episodes", ["channel_id"])


def downgrade() -> None:
    op.drop_index("ix_episodes_channel_id", table_name="episodes")
    op.drop_table("episodes")
