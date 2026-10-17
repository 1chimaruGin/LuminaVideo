"""How a dub sits over the creator's own sound, kept with the project.

`{original, fade}`: whether the original is heard between the dubbed lines or muted for the
whole video, and whether it fades around each line or switches. Empty for every existing
project, which reads as the defaults — heard between lines, faded.

Revision ID: 9b1c4e7a2d55
Revises: 3f8a6c2d9e14
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "9b1c4e7a2d55"
down_revision: str | None = "3f8a6c2d9e14"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "projects",
        sa.Column(
            "dub_audio",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )


def downgrade() -> None:
    op.drop_column("projects", "dub_audio")
