"""Add an invoice's versioned review history."""
from alembic import op
import sqlalchemy as sa


revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "invoice_review_events",
        sa.Column("invoice_id", sa.Integer(), sa.ForeignKey("invoices.id"), primary_key=True),
        sa.Column("version", sa.Integer(), primary_key=True),
        sa.Column("state", sa.String(12), nullable=False),
        sa.Column("reviewer", sa.String(80), nullable=False),
        sa.Column("note", sa.String(1000), nullable=False),
        sa.Column("created_at", sa.String(32), nullable=False),
        sa.Column("request_id", sa.String(36), nullable=False),
        sa.Column("assessment", sa.JSON(), nullable=False),
        sa.UniqueConstraint("invoice_id", "request_id", name="uq_review_invoice_request"),
        sa.CheckConstraint("version >= 1", name="ck_review_version"),
        sa.CheckConstraint("state IN ('open','cleared','escalated')", name="ck_review_state"),
    )


def downgrade():
    op.drop_table("invoice_review_events")
