"""The creator's library: characters and places, drawn once and kept for every video.

Revision ID: 8f1c2d3e4a5b
Revises: 5e2b8c4d9a17
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "8f1c2d3e4a5b"
down_revision: str | None = "5e2b8c4d9a17"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "library_items",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("channel_id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.String(length=12), nullable=False),
        sa.Column("name", sa.String(length=60), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("look", sa.String(length=24), nullable=False),
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["channel_id"], ["channels.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_library_items_channel_id", "library_items", ["channel_id"])


def downgrade() -> None:
    op.drop_index("ix_library_items_channel_id", table_name="library_items")
    op.drop_table("library_items")
