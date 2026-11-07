"""Join the two lines of migrations: the Studio's (episodes, shows, samples, the avatar) and
the episode splitter's (`splits`). Both grew from the same parent, and neither touches the
other's tables, so there is nothing to do but agree on one head.

Revision ID: b8d0f2a4c6e8
Revises: a7c9e1f3b5d7, c94f0638852f
"""

from __future__ import annotations

revision: str = "b8d0f2a4c6e8"
down_revision: tuple[str, ...] = ("a7c9e1f3b5d7", "c94f0638852f")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
