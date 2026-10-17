"""The export shape the editor is on, kept with the project.

It was the editor's own state, then the browser's: every visit — or every other device — opened
on "original" again, under captions and text placed for the shape picked last time. Null for
every existing project, which the editor reads as "original", exactly what it showed before.

Revision ID: 3f8a6c2d9e14
Revises: 7d2e5b8c1a90
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "3f8a6c2d9e14"
down_revision: str | None = "7d2e5b8c1a90"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("projects", sa.Column("edit_shape", sa.String(length=16), nullable=True))


def downgrade() -> None:
    op.drop_column("projects", "edit_shape")
