"""A Series show: named once, with its format, who "you" is, its look, voice and languages,
which every episode made in it starts from.

Episodes made before shows existed stay on their own (`show_id` null).

Revision ID: e5a7c9d1f3b5
Revises: d4f6b8c0e2a4
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e5a7c9d1f3b5"
down_revision: str | None = "d4f6b8c0e2a4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "shows",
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
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("format", sa.String(length=24), nullable=False),
        sa.Column("character", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("look", sa.String(length=16), nullable=False, server_default="sketch"),
        sa.Column("language", sa.String(length=16), nullable=False, server_default="en"),
        sa.Column("subtitles", sa.String(length=16), nullable=True),
        sa.Column("voice", sa.String(length=64), nullable=False, server_default=""),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_shows_channel_id", "shows", ["channel_id"])
    op.add_column(
        "episodes",
        sa.Column(
            "show_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("shows.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_index("ix_episodes_show_id", "episodes", ["show_id"])


def downgrade() -> None:
    op.drop_index("ix_episodes_show_id", table_name="episodes")
    op.drop_column("episodes", "show_id")
    op.drop_index("ix_shows_channel_id", table_name="shows")
    op.drop_table("shows")
