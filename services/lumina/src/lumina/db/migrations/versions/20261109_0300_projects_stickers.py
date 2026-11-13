"""Stickers over the video: `projects.stickers`, `{layers: [...]}`.

Each layer is a built-in sticker (`kind/style`, from `compose.stickers`) with its size, time
window and a position per export shape, as a text layer has. Empty on every existing project,
which is what every render did before this column existed: no stickers.

Revision ID: 5e8a3c1f7b24
Revises: c94f0638852f
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "5e8a3c1f7b24"
down_revision: str | None = "c94f0638852f"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "projects",
        sa.Column(
            "stickers",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )


def downgrade() -> None:
    op.drop_column("projects", "stickers")
