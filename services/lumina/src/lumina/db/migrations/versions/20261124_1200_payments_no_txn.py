"""KBZPay payments without a transaction number (#35): the receipt alone is enough.

A receipt pays once, by its picture — stored by content, so the same file is the same asset —
unless that payment was rejected.

Revision ID: f3c5e7a9b1d3
Revises: e2b4d6f8a0c2
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "f3c5e7a9b1d3"
down_revision: str | None = "e2b4d6f8a0c2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_index("uq_payments_txn_live", table_name="payments")
    op.drop_column("payments", "txn")
    op.create_index(
        "uq_payments_receipt_live",
        "payments",
        ["receipt_asset_id"],
        unique=True,
        postgresql_where=sa.text("state <> 'rejected'"),
    )


def downgrade() -> None:
    op.drop_index("uq_payments_receipt_live", table_name="payments")
    op.add_column("payments", sa.Column("txn", sa.String(40), nullable=False, server_default=""))
    op.create_index(
        "uq_payments_txn_live",
        "payments",
        ["txn"],
        unique=True,
        postgresql_where=sa.text("state <> 'rejected'"),
    )
