"""Persistent invoice model. Money is stored in integer minor units (paise/cents)."""
from datetime import date
from sqlalchemy import BigInteger, CheckConstraint, Date, ForeignKey, Index, JSON, String, UniqueConstraint, event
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


class InvoiceReviewEvent(Base):
    __tablename__ = "invoice_review_events"
    __table_args__ = (
        UniqueConstraint("invoice_id", "request_id", name="uq_review_invoice_request"),
        CheckConstraint("version >= 1", name="ck_review_version"),
        CheckConstraint("state IN ('open','cleared','escalated')", name="ck_review_state"),
    )
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"), primary_key=True)
    version: Mapped[int] = mapped_column(primary_key=True)
    state: Mapped[str] = mapped_column(String(12))
    reviewer: Mapped[str] = mapped_column(String(80))
    reviewer_user_id: Mapped[int | None] = mapped_column(ForeignKey("user_accounts.id"))
    note: Mapped[str] = mapped_column(String(1000))
    created_at: Mapped[str] = mapped_column(String(32))
    request_id: Mapped[str] = mapped_column(String(36))
    assessment: Mapped[dict] = mapped_column(JSON)


class UserAccount(Base):
    __tablename__ = "user_accounts"
    __table_args__ = (
        CheckConstraint("role IN ('admin','reviewer','viewer','customer')", name="ck_user_role"),
        UniqueConstraint("username_key", name="uq_user_username_key"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64))
    username_key: Mapped[str] = mapped_column(String(64))
    password_hash: Mapped[str] = mapped_column(String(180))
    role: Mapped[str] = mapped_column(String(8))
    enabled: Mapped[bool] = mapped_column(default=True)


class UserSession(Base):
    __tablename__ = "user_sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user_accounts.id"), index=True)
    expires_at: Mapped[int] = mapped_column(BigInteger, index=True)


class LoginThrottle(Base):
    __tablename__ = "login_throttles"
    bucket: Mapped[str] = mapped_column(String(64), primary_key=True)
    attempts: Mapped[int]
    expires_at: Mapped[int] = mapped_column(BigInteger, index=True)


class SupportTicket(Base):
    __tablename__ = "support_tickets"
    __table_args__ = (
        UniqueConstraint("customer_id", "request_id", name="uq_ticket_customer_request"),
        CheckConstraint("status IN ('open','closed')", name="ck_ticket_status"),
        Index("ix_support_customer_id", "customer_id", "id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("user_accounts.id"))
    subject: Mapped[str] = mapped_column(String(160))
    status: Mapped[str] = mapped_column(String(8))
    created_at: Mapped[str] = mapped_column(String(32))
    updated_at: Mapped[str] = mapped_column(String(32))
    request_id: Mapped[str] = mapped_column(String(36))


class SupportMessage(Base):
    __tablename__ = "support_messages"
    __table_args__ = (
        UniqueConstraint("ticket_id", "author_id", "request_id", name="uq_support_reply_request"),
        Index("ix_support_message_ticket", "ticket_id", "id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("support_tickets.id"))
    author_id: Mapped[int] = mapped_column(ForeignKey("user_accounts.id"))
    author_role: Mapped[str] = mapped_column(String(8))
    body: Mapped[str] = mapped_column(String(4000))
    created_at: Mapped[str] = mapped_column(String(32))
    request_id: Mapped[str] = mapped_column(String(36))


class AppSetting(Base):
    """Installation-wide switches that administrators control."""
    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(String(200))
