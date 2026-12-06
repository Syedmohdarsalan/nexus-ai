"""History shared by individual assessments, queue scans and review evidence."""
from collections import defaultdict, deque

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Invoice, invoice_identity
from .risk import HISTORY_LIMIT, RiskAssessment, assess_invoice


def prior_amounts(db: Session, invoice: Invoice) -> list[int]:
    vendor_key, number_key = invoice_identity(invoice.vendor_name, invoice.invoice_number)
    cutoff_id = invoice.id
    if invoice.vendor_key is None:
        # A legacy spelling variant uses the original invoice's intake position.
        owner_id = db.scalar(select(Invoice.id).where(
            Invoice.vendor_key == vendor_key, Invoice.invoice_key == number_key,
        ))
        if owner_id is not None:
            cutoff_id = owner_id

    query = select(Invoice.amount_minor).where(
        Invoice.vendor_key == vendor_key, Invoice.currency == invoice.currency,
        Invoice.id < cutoff_id,
    ).order_by(Invoice.id.desc()).limit(HISTORY_LIMIT)
    return list(db.scalars(query))


class VendorHistory:
    """Assess canonical invoices in intake order, keeping one bounded window per vendor and currency."""

    def __init__(self):
        self.amounts: dict[tuple[str, str], deque[int]] = defaultdict(lambda: deque(maxlen=HISTORY_LIMIT))

    def assess_next(self, invoice: Invoice) -> RiskAssessment:
        amounts = self.amounts[invoice.vendor_key, invoice.currency]
        result = assess_invoice(invoice, list(amounts))
        amounts.appendleft(invoice.amount_minor)
        return result
