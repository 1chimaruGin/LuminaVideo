"""The words of each heard line, with when each was said.

The editor cuts a video by its transcript: deleting "um" from a line removes those few
hundred milliseconds from the edit. That needs every word's own time, which the speech
engines already return and which was dropped when words were grouped into lines. Kept on
the scene, as `[text, start_ms, end_ms]` on the source's clock; empty for every line made
before this, and for any line that was read from a file or written rather than heard.

Revision ID: 3a9d6f2c8e41
Revises: 7c3f1a9e5b20
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "3a9d6f2c8e41"
down_revision: str | None = "7c3f1a9e5b20"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "scenes",
        sa.Column(
            "words",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("scenes", "words")
