"""Preserve existing invoices and index the oldest record for each normalized identity."""
from alembic import context, op
import sqlalchemy as sa


revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    if context.is_offline_mode():
        raise RuntimeError("Run alembic upgrade head online to normalize existing invoice records.")

    op.add_column("invoices", sa.Column("vendor_key", sa.String(), nullable=True))
    op.add_column("invoices", sa.Column("invoice_key", sa.String(), nullable=True))
    op.create_index("uq_invoice_identity", "invoices", ["vendor_key", "invoice_key"], unique=True)

    connection = op.get_bind()
    invoices = sa.table("invoices", sa.column("id"), sa.column("vendor_name"), sa.column("invoice_number"))
    ordered = sa.select(invoices).order_by(invoices.c.id).limit(500)
    page = ordered
    claim_identity = sa.text("""
        UPDATE invoices SET vendor_key = :vendor, invoice_key = :number
        WHERE id = :id AND NOT EXISTS (
            SELECT 1 FROM invoices WHERE vendor_key = :vendor AND invoice_key = :number
        )
    """)
    while rows := connection.execute(page).all():
        # The unique index keeps the earliest match across batches. Later spelling
        # variants retain their original IDs and values, with the two keys left NULL.
        connection.execute(claim_identity, [
            {"id": row.id, "vendor": row.vendor_name.strip().casefold(),
             "number": row.invoice_number.strip().casefold()}
            for row in rows
        ])
        page = ordered.where(invoices.c.id > rows[-1].id)


def downgrade():
    op.drop_index("uq_invoice_identity", table_name="invoices")
    op.drop_column("invoices", "invoice_key")
    op.drop_column("invoices", "vendor_key")
