"""Several videos joined into one — see `db.models.Combine`.

A new table and nothing else, so it works on any existing data. The JSON column defaults to an
empty list on the server too, as the splits table's do.

Revision ID: 5d2b8e41c7a9
Revises: 7a1c3e5f9b20
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "5d2b8e41c7a9"
down_revision: str | None = "7a1c3e5f9b20"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "combines",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("channel_id", sa.UUID(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("state", sa.String(length=12), server_default="working", nullable=False),
        sa.Column(
            "parts", postgresql.JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False
        ),
        sa.Column("asset_id", sa.UUID(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(["channel_id"], ["channels.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["asset_id"], ["assets.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_combines_channel_id", "combines", ["channel_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_combines_channel_id", table_name="combines")
    op.drop_table("combines")
