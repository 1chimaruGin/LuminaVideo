"""A picture for the account: the round avatar on the Profile page and in the top bar.

Revision ID: a7c9e1f3b5d7
Revises: f6b8d0e2a4c6
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a7c9e1f3b5d7"
down_revision: str | None = "f6b8d0e2a4c6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    #: No ON DELETE: a file still shown as someone's picture must refuse to be deleted, which is
    #: how a replaced picture is dropped only when nobody else uses the same bytes.
    op.add_column(
        "users",
        sa.Column(
            "avatar_asset_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("assets.id", name="fk_users_avatar_asset_id"),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_constraint("fk_users_avatar_asset_id", "users", type_="foreignkey")
    op.drop_column("users", "avatar_asset_id")
