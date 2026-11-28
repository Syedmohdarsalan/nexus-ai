"""Persistent invoice model. Money is stored in integer minor units (paise/cents)."""
from datetime import date
from sqlalchemy import BigInteger, CheckConstraint, Date, Index, String, UniqueConstraint, event
from sqlalchemy.orm import Mapped, mapped_column
from .database import Base


def invoice_identity(vendor_name: str, invoice_number: str) -> tuple[str, str]:
    return vendor_name.strip().casefold(), invoice_number.strip().casefold()


class Invoice(Base):
    __tablename__ = "invoices"
    __table_args__ = (
        UniqueConstraint("vendor_name", "invoice_number", name="uq_vendor_invoice"),
        Index("uq_invoice_identity", "vendor_key", "invoice_key", unique=True),
        CheckConstraint("amount_minor > 0", name="ck_positive_amount"),
        CheckConstraint("currency IN ('INR','USD','EUR')", name="ck_currency"),
        CheckConstraint("status = 'pending_review'", name="ck_initial_status"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_number: Mapped[str] = mapped_column(String(80))
    vendor_name: Mapped[str] = mapped_column(String(120))
    # A pre-migration spelling variant can share its identity with an older row.
    vendor_key: Mapped[str | None] = mapped_column(String)
    invoice_key: Mapped[str | None] = mapped_column(String)
    amount_minor: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(3))
    due_date: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(30), default="pending_review")


@event.listens_for(Invoice, "before_insert")
def set_invoice_identity(mapper, connection, invoice):
    invoice.vendor_key, invoice.invoice_key = invoice_identity(invoice.vendor_name, invoice.invoice_number)
