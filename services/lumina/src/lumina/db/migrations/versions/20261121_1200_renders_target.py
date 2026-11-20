"""Exports made in the browser — `renders.target` and `renders.plan`.

Two columns and nothing else. `target` is filled with "server" on the server side, so every
existing render — all of which the render pool made — reads as what it was; `plan` is nullable
and stays empty on them.

Revision ID: 3f6a9c2e1d84
Revises: 5d2b8e41c7a9
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "3f6a9c2e1d84"
down_revision: str | None = "5d2b8e41c7a9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "renders",
        sa.Column("target", sa.String(length=8), server_default="server", nullable=False),
    )
    op.add_column("renders", sa.Column("plan", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("renders", "plan")
    op.drop_column("renders", "target")
