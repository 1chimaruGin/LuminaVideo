"""Where the picture sits inside each export shape, and the text laid over it.

One JSONB column on `projects`, keyed by aspect (`"9:16"`, `"1:1"`, `"16:9"`), each value
`{x, y, zoom}`. Empty means every shape is a centred fill — exactly what every render did
before this column existed, so existing projects render byte-for-byte as they did.

Keyed per shape rather than one setting for all of them because the crop is a different
crop in each: framing a face for a 9:16 export moves a 16:9 one nowhere it needed to go.

`texts` is the project's text layers (`{layers: [...]}`) — titles, labels, "PART - 7" — as
many as the creator adds, each with its own look, size, time window and a position per shape.

`blurs` is the regions of the creator's footage to blur (`{regions: [...]}`) — an old burnt-in
subtitle, a logo — positioned on the source picture so they cover it in every shape.

`sequence` is the edit (`{clips: [{id, asset_id, in_ms, out_ms}]}`): which stretches of which
uploads make the finished video, in order — trims, cuts and joined videos. Empty is the whole
upload once. `scenes.source_asset_id` says which upload a line was said in, now that a project
can have several; null is the project's own `source_asset_id`.

Revision ID: 7d2e5b8c1a90
Revises: c4e91d7a2b60
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "7d2e5b8c1a90"
down_revision: str | None = "c4e91d7a2b60"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "projects",
        sa.Column(
            "framing",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )
    op.add_column(
        "projects",
        sa.Column(
            "texts",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )


    op.add_column(
        "projects",
        sa.Column(
            "blurs",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )


    op.add_column(
        "projects",
        sa.Column(
            "sequence",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )
    op.add_column("scenes", sa.Column("source_asset_id", sa.UUID(), nullable=True))
    op.add_column("renders", sa.Column("fingerprint", sa.String(length=64), nullable=True))
    op.create_foreign_key(
        "fk_scenes_source_asset", "scenes", "assets", ["source_asset_id"], ["id"]
    )


def downgrade() -> None:
    op.drop_column("renders", "fingerprint")
    op.drop_constraint("fk_scenes_source_asset", "scenes", type_="foreignkey")
    op.drop_column("scenes", "source_asset_id")
    op.drop_column("projects", "sequence")
    op.drop_column("projects", "blurs")
    op.drop_column("projects", "texts")
    op.drop_column("projects", "framing")
