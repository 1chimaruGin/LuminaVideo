"""Who says "I" in a first-person recap, so the voice picker can tell a voice that does not match.

Nullable and left null on every existing project: a recap written before this was never asked
the lead's gender, and guessing it now would warn against voices the creator chose knowingly.

Revision ID: a1fb89eb022e
Revises: b7d1e4f9c2a6
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "a1fb89eb022e"
down_revision: str | None = "b7d1e4f9c2a6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("projects", sa.Column("narrator_gender", sa.String(length=8), nullable=True))


def downgrade() -> None:
    op.drop_column("projects", "narrator_gender")
