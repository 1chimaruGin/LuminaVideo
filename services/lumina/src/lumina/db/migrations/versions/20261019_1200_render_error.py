"""Why a render failed, in a sentence the delivery screen can show.

The reason lived only on the captions or compose job, which the Studio has no link to, so a
failed export could only say "did not finish". Null for every render that has not failed.

Revision ID: 7c3f1a9e5b20
Revises: 5d2e8b4c1a70
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "7c3f1a9e5b20"
down_revision: str | None = "5d2e8b4c1a70"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("renders", sa.Column("error", sa.String(length=500), nullable=True))


def downgrade() -> None:
    op.drop_column("renders", "error")
