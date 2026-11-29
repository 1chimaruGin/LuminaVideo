"""Payments by USDT or USDC as well as KBZPay: the method, the coin and the transaction.

Revision ID: c6f8b0d2e4a6
Revises: b5e7a9c1d3f5
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "c6f8b0d2e4a6"
down_revision: str | None = "b5e7a9c1d3f5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "payments",
        sa.Column("method", sa.String(16), nullable=False, server_default="kbzpay"),
    )
    op.alter_column("payments", "kyat", existing_type=sa.Integer(), nullable=True)
    op.add_column("payments", sa.Column("usd_cents", sa.Integer(), nullable=True))
    op.add_column("payments", sa.Column("coin", sa.String(8), nullable=True))
    op.add_column("payments", sa.Column("network", sa.String(40), nullable=True))
    op.add_column("payments", sa.Column("txid", sa.String(120), nullable=True))
    op.create_index(
        "uq_payments_txid_live",
        "payments",
        ["txid"],
        unique=True,
        postgresql_where=sa.text("state <> 'rejected' AND txid IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_payments_txid_live", table_name="payments")
    op.drop_column("payments", "txid")
    op.drop_column("payments", "network")
    op.drop_column("payments", "coin")
    op.drop_column("payments", "usd_cents")
    op.execute("UPDATE payments SET kyat = 0 WHERE kyat IS NULL")
    op.alter_column("payments", "kyat", existing_type=sa.Integer(), nullable=False)
    op.drop_column("payments", "method")
