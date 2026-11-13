"""Whose work each job is (`jobs.user_id`), so the queue can take creators in turns rather than
oldest first, where one creator's ten exports kept everyone else waiting behind them.

Jobs still queued or running get their owner from their project's channel where they have one;
the rest stay null, which the queue reads as the system's own work. Finished jobs are history
and are left as they are.

Revision ID: 7a1c3e5f9b20
Revises: 696c06478bd7
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "7a1c3e5f9b20"
down_revision: str | None = "696c06478bd7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "jobs",
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.execute(
        """
        UPDATE jobs j
           SET user_id = c.user_id
          FROM projects p
          JOIN channels c ON c.id = p.channel_id
         WHERE j.project_id = p.id
           AND j.status IN ('queued', 'running')
        """
    )
    #: What `claim` reads to see whose turn it is: the pool's last hour of claims.
    op.create_index("ix_jobs_served", "jobs", ["pool", "claimed_at"])


def downgrade() -> None:
    op.drop_index("ix_jobs_served", table_name="jobs")
    op.drop_column("jobs", "user_id")
