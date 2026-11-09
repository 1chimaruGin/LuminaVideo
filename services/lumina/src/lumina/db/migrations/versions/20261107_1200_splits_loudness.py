"""A split keeps its sound's loudness along the video, to draw where people talk under the
cuts — see `stages.split.loudness`. Empty for every split measured before.

Revision ID: c9e1f3a5b7d9
Revises: b8d0f2a4c6e8
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c9e1f3a5b7d9"
down_revision: str | None = "b8d0f2a4c6e8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "splits",
        sa.Column(
            "loudness", postgresql.JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False
        ),
    )


def downgrade() -> None:
    op.drop_column("splits", "loudness")
