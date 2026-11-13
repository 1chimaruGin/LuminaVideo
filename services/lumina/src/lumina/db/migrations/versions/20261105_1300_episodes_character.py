"""Who "you" is in a Series episode, and the look its pictures are drawn in.

Existing episodes were all Stick on sketchbook paper, which is what the defaults say.

Revision ID: d4f6b8c0e2a4
Revises: c3e5a7b9d1f2
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "d4f6b8c0e2a4"
down_revision: str | None = "c3e5a7b9d1f2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "episodes",
        sa.Column("character", postgresql.JSONB(), nullable=False, server_default="{}"),
    )
    op.add_column(
        "episodes",
        sa.Column("look", sa.String(length=16), nullable=False, server_default="sketch"),
    )


def downgrade() -> None:
    op.drop_column("episodes", "look")
    op.drop_column("episodes", "character")
