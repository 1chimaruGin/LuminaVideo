"""What a scene looked like before its last change in the editor, and what that change was.

The editor's magic — a restyle, a face swap, a lip sync, a dance — changes one scene's
picture in place. The creator then compares the new one with the old, keeps it or puts the
old one back, so the old one has to survive the change: `before_asset_id` holds it until they
decide, and `magic` names the change for the label on the comparison ("After · Anime").

Revision ID: 5e2b8c4d9a17
Revises: 3a9d6f2c8e41
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "5e2b8c4d9a17"
down_revision: str | None = "3a9d6f2c8e41"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("scenes", sa.Column("before_asset_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        "fk_scenes_before_asset", "scenes", "assets", ["before_asset_id"], ["id"]
    )
    op.add_column("scenes", sa.Column("magic", sa.String(length=40), nullable=True))


def downgrade() -> None:
    op.drop_column("scenes", "magic")
    op.drop_constraint("fk_scenes_before_asset", "scenes", type_="foreignkey")
    op.drop_column("scenes", "before_asset_id")
