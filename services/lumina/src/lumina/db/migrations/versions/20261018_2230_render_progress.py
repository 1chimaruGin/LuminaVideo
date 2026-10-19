"""How far along a render is, 0 to 100, so the delivery screen can say so.

Null until a worker starts on it — every existing render, and one still waiting in the queue.

Revision ID: 5d2e8b4c1a70
Revises: 9b1c4e7a2d55
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "5d2e8b4c1a70"
down_revision: str | None = "9b1c4e7a2d55"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("renders", sa.Column("progress", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("renders", "progress")
