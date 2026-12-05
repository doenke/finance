"""instruments: price source "auto" (order from the settings) instead of onvista/Yahoo first

The symbol picked so far stays remembered for its source (details.onvista_symbol / details.yahoo_symbol).

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-05
"""

import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from sqlalchemy.dialects.postgresql import JSONB

    conn = op.get_bind()
    details_type = JSONB() if conn.dialect.name == "postgresql" else sa.JSON()
    instruments = sa.table(
        "instruments",
        sa.column("id", sa.Integer),
        sa.column("price_source", sa.String),
        sa.column("price_symbol", sa.String),
        sa.column("details", details_type),
    )
    rows = conn.execute(sa.select(instruments).where(instruments.c.price_source.in_(("onvista", "yahoo")))).all()
    for r in rows:
        details = dict(r.details or {})
        if r.price_symbol and not details.get(f"{r.price_source}_symbol"):
            details[f"{r.price_source}_symbol"] = r.price_symbol
        conn.execute(instruments.update().where(instruments.c.id == r.id).values(price_source="auto", price_symbol=None, details=details))
    # the chain no longer has the step "own"
    state = sa.table("app_state", sa.column("key", sa.String), sa.column("value", details_type))
    row = conn.execute(sa.select(state.c.value).where(state.c.key == "price_chain")).first()
    if row and isinstance(row.value, dict) and isinstance(row.value.get("order"), list):
        order = [s for s in row.value["order"] if s != "own"] or ["onvista", "yahoo", "eodhd", "onvista_quote"]
        conn.execute(state.update().where(state.c.key == "price_chain").values(value={"order": order}))


def downgrade() -> None:
    pass
