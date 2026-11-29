"""Read-only risk assessments for saved invoices."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .database import get_db
from .models import Invoice, invoice_identity
from .risk import HISTORY_LIMIT, RiskAssessment, assess_invoice

router = APIRouter(prefix="/api/v1", tags=["Invoice review"])


def prior_amounts(db: Session, invoice: Invoice) -> list[int]:
    vendor_key, number_key = invoice_identity(invoice.vendor_name, invoice.invoice_number)
    cutoff_id = invoice.id
    if invoice.vendor_key is None:
        # Older databases may retain two spellings of one invoice. Use the original
        # record's intake position so neither spelling contributes to its own baseline.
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


@router.get("/invoices/{invoice_id}/risk", response_model=RiskAssessment, summary="Explain an invoice's risk flags")
def invoice_risk(invoice_id: int, db: Session = Depends(get_db)) -> RiskAssessment:
    """Compare the amount with the demo policy and the vendor's earlier invoices in the same currency."""
    invoice = db.get(Invoice, invoice_id)
    if invoice is None:
        raise HTTPException(404, detail="Invoice not found.")
    return assess_invoice(invoice, prior_amounts(db, invoice))
