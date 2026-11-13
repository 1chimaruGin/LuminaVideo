"""Join the two lines of migrations: the Studio's (episodes, shows, samples, the avatar, the
splits' loudness) and the stickers on a project (`projects.stickers`). Both grew from the same
parent, and neither touches the other's tables, so there is nothing to do but agree on one head.

Revision ID: 696c06478bd7
Revises: c9e1f3a5b7d9, 5e8a3c1f7b24
"""

from __future__ import annotations

revision: str = "696c06478bd7"
down_revision: tuple[str, ...] = ("c9e1f3a5b7d9", "5e8a3c1f7b24")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
