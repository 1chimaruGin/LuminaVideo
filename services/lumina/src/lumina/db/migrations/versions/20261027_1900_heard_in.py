"""What a project's first upload was listened to as, so a joined video is listened to the same.

Revision ID: 3c7d9e1f2a4b
Revises: 8f1c2d3e4a5b
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "3c7d9e1f2a4b"
down_revision: str | None = "8f1c2d3e4a5b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("projects", sa.Column("heard_in", sa.String(length=16), nullable=True))


def downgrade() -> None:
    op.drop_column("projects", "heard_in")
