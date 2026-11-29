"""Library characters get an @name and a voice of their own.

Revision ID: b5e7a9c1d3f5
Revises: a4d6f8b0c2e4
"""

from __future__ import annotations

import unicodedata

import sqlalchemy as sa
from alembic import op

revision: str = "b5e7a9c1d3f5"
down_revision: str | None = "a4d6f8b0c2e4"
branch_labels = None
depends_on = None


def _free(name: str, taken: set[str]) -> str:
    """`domain.handles.free` as it was when this ran, kept here so the step never changes."""
    ok = lambda ch: ch == "_" or ch.isalnum() or unicodedata.category(ch).startswith("M")  # noqa: E731
    base = "".join(ch for ch in unicodedata.normalize("NFC", name.strip()).casefold() if ok(ch))
    base = base[:30] or "character"
    candidate, n = base, 2
    while candidate in taken:
        candidate = base[: 30 - len(str(n))] + str(n)
        n += 1
    return candidate


def upgrade() -> None:
    op.add_column("library_items", sa.Column("handle", sa.String(40), nullable=True))
    op.add_column("library_items", sa.Column("voice", sa.String(120), nullable=True))
    #: Every character there already gets an @name from their name, oldest first.
    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            "SELECT id, channel_id, name FROM library_items WHERE kind = 'person' "
            "ORDER BY channel_id, created_at"
        )
    ).fetchall()
    taken: dict[str, set[str]] = {}
    for row in rows:
        mine = taken.setdefault(str(row.channel_id), set())
        handle = _free(row.name, mine)
        mine.add(handle)
        bind.execute(
            sa.text("UPDATE library_items SET handle = :h WHERE id = :id"),
            {"h": handle, "id": row.id},
        )
    op.create_index(
        "uq_library_items_channel_handle",
        "library_items",
        ["channel_id", sa.text("lower(handle)")],
        unique=True,
        postgresql_where=sa.text("handle IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_library_items_channel_handle", table_name="library_items")
    op.drop_column("library_items", "voice")
    op.drop_column("library_items", "handle")
