"""Add customer-only accounts and ticket conversations."""
from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def role_constraint(allowed):
    with op.batch_alter_table("user_accounts") as batch:
        batch.drop_constraint("ck_user_role", type_="check")
        batch.create_check_constraint("ck_user_role", f"role IN ({allowed})")


def upgrade():
    role_constraint("'admin','reviewer','viewer','customer'")
    op.create_table(
        "support_tickets",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("customer_id", sa.Integer, sa.ForeignKey("user_accounts.id"), nullable=False),
        sa.Column("subject", sa.String(160), nullable=False),
        sa.Column("status", sa.String(8), nullable=False),
        sa.Column("created_at", sa.String(32), nullable=False),
        sa.Column("updated_at", sa.String(32), nullable=False),
        sa.Column("request_id", sa.String(36), nullable=False),
        sa.UniqueConstraint("customer_id", "request_id", name="uq_ticket_customer_request"),
        sa.CheckConstraint("status IN ('open','closed')", name="ck_ticket_status"),
    )
    op.create_index("ix_support_customer_id", "support_tickets", ["customer_id", "id"])
    op.create_table(
        "support_messages",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("ticket_id", sa.Integer, sa.ForeignKey("support_tickets.id"), nullable=False),
        sa.Column("author_id", sa.Integer, sa.ForeignKey("user_accounts.id"), nullable=False),
        sa.Column("author_role", sa.String(8), nullable=False),
        sa.Column("body", sa.String(4000), nullable=False),
        sa.Column("created_at", sa.String(32), nullable=False),
        sa.Column("request_id", sa.String(36), nullable=False),
        sa.UniqueConstraint("ticket_id", "author_id", "request_id", name="uq_support_reply_request"),
    )
    op.create_index("ix_support_message_ticket", "support_messages", ["ticket_id", "id"])


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT COUNT(*) FROM user_accounts WHERE role='customer'")):
        raise RuntimeError("Revision 0004 cannot store customer accounts. Restore a pre-0005 backup to roll back these records.")
    op.drop_table("support_messages")
    op.drop_table("support_tickets")
    role_constraint("'admin','reviewer','viewer'")
