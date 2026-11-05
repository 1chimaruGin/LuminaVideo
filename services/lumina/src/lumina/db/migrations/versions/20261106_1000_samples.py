"""Make one like this: a creator's sample video and the recipe read from it; a show made in that
recipe (its look, roles, languages, motion and length); and each episode's other language
versions.

Revision ID: f6b8d0e2a4c6
Revises: e5a7c9d1f3b5
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "f6b8d0e2a4c6"
down_revision: str | None = "e5a7c9d1f3b5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "samples",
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
        sa.Column("video_asset_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("assets.id")),
        sa.Column("name", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("state", sa.String(length=16), nullable=False, server_default="studying"),
        sa.Column("recipe", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("strip", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("problem", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_samples_channel_id", "samples", ["channel_id"])
    op.add_column(
        "shows",
        sa.Column(
            "sample_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("samples.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column("shows", sa.Column("recipe", postgresql.JSONB(), nullable=False, server_default="{}"))
    op.add_column("shows", sa.Column("roles", postgresql.JSONB(), nullable=False, server_default="[]"))
    op.add_column("shows", sa.Column("also", postgresql.JSONB(), nullable=False, server_default="[]"))
    op.add_column("shows", sa.Column("motion", sa.String(length=8), nullable=False, server_default="all"))
    op.add_column("shows", sa.Column("seconds", sa.Integer(), nullable=False, server_default="60"))
    op.add_column(
        "episodes", sa.Column("versions", postgresql.JSONB(), nullable=False, server_default="{}")
    )


def downgrade() -> None:
    op.drop_column("episodes", "versions")
    for c in ("seconds", "motion", "also", "roles", "recipe", "sample_id"):
        op.drop_column("shows", c)
    op.drop_index("ix_samples_channel_id", table_name="samples")
    op.drop_table("samples")
