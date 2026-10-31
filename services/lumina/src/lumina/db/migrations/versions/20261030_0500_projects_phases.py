"""One record per phase running as a chain of jobs, not only the prepare phase.

Voicing on request and joining a clip run as chains too, and each has its own progress: a voice
being made must not read as the project being prepared. `preparation` becomes `phases`, keyed by
phase, and a record already there is kept as the prepare phase's.

Revision ID: b7d1e4f9c2a6
Revises: a5bcc79aa87d
"""

from __future__ import annotations

from alembic import op

revision: str = "b7d1e4f9c2a6"
down_revision: str | None = "a5bcc79aa87d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("projects", "preparation", new_column_name="phases")
    op.execute(
        "UPDATE projects SET phases = jsonb_build_object('prepare', phases) WHERE phases IS NOT NULL"
    )


def downgrade() -> None:
    op.execute("UPDATE projects SET phases = phases -> 'prepare' WHERE phases IS NOT NULL")
    op.alter_column("projects", "phases", new_column_name="preparation")
