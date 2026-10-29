"""Where a project's recipe phase is, while its steps run as jobs one after another.

Nullable and left null on every existing row: those projects were prepared inside the request
that made them, and null means ready.

Revision ID: a5bcc79aa87d
Revises: 3c7d9e1f2a4b
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a5bcc79aa87d"
down_revision: str | None = "3c7d9e1f2a4b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("projects", sa.Column("preparation", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("projects", "preparation")
