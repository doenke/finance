"""taxes: allowance orders (Freistellungsaufträge) and withheld capital income tax as its own booking kind

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-02
"""

import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tax_exemption_orders",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("year", sa.Integer, nullable=False, index=True),
        sa.Column("unit", sa.String(20), nullable=False),
        sa.Column("institution", sa.String(120), nullable=False, server_default=""),
        sa.Column("amount", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.Column("note", sa.Text, nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("year", "unit", "institution"),
    )
    from finanzen.services.txkind import is_capital_tax

    # withheld capital income tax booked by the bank (not the tax split off interest, that stays 'interest')
    conn = op.get_bind()
    rows = conn.execute(sa.text("SELECT id, counterparty, purpose FROM transactions WHERE kind = 'other'")).all()
    ids = [r.id for r in rows if is_capital_tax(r.counterparty or "", r.purpose or "")]
    if ids:
        conn.execute(sa.text("UPDATE transactions SET kind = 'tax' WHERE id = ANY(:ids)"), {"ids": ids})
    conn.execute(sa.text("UPDATE transactions SET kind = 'tax' WHERE kind = 'other' AND external_id LIKE :pattern"), {"pattern": "%:tax"})


def downgrade() -> None:
    op.drop_table("tax_exemption_orders")
