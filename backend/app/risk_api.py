"""Risk assessments and workflow states for the prioritized invoice review queue."""
from heapq import nsmallest
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session, aliased

from .auth import require_live_reader
from .database import get_db
from .demo_store import demo_detail, demo_queue
from .models import Invoice, InvoiceReviewEvent
from .review_decisions import ReviewState
from .risk import RiskAssessment, RiskPriority, assess_invoice
from .risk_history import VendorHistory, prior_amounts

router = APIRouter(prefix="/api/v1", tags=["Invoice review"], dependencies=[Depends(require_live_reader)])
Source = Literal["live", "demo"]
PriorityFilter = Literal["flagged", "all", "high", "review", "routine"]
Currency = Literal["INR", "USD", "EUR"]
PRIORITY_ORDER = {"high": 0, "review": 1, "routine": 2}


class ReviewedInvoice(RiskAssessment):
    review_state: ReviewState
    review_version: int


class ReviewQueue(BaseModel):
    items: list[ReviewedInvoice]
    total: int
    counts: dict[RiskPriority, int]
    limit: int
    offset: int
    source: Source


def invoices_with_latest_review():
    event = InvoiceReviewEvent
    history = aliased(event)
    latest_version = select(func.max(history.version)).where(history.invoice_id == Invoice.id).correlate(Invoice).scalar_subquery()
    return select(Invoice, func.coalesce(event.state, "open"), func.coalesce(event.version, 0)).outerjoin(
        event, and_(event.invoice_id == Invoice.id, event.version == latest_version),
    )


def reviewed(assessment: RiskAssessment, state: ReviewState, version: int) -> ReviewedInvoice:
    return ReviewedInvoice(**dict(assessment), review_state=state, review_version=version)


@router.get("/invoices/{invoice_id}/risk", response_model=ReviewedInvoice, summary="Explain an invoice's risk flags")
def invoice_risk(invoice_id: int, source: Source = "live", db: Session = Depends(get_db)) -> ReviewedInvoice:
    """Compare the amount with the demo policy and the vendor's earlier invoices in the same currency."""
    if source == "demo":
        result = demo_detail(invoice_id)
        if result is not None:
            return result
        raise HTTPException(404, detail="Demo invoice not found.")

    row = db.execute(invoices_with_latest_review().where(Invoice.id == invoice_id)).one_or_none()
    if row is None:
        raise HTTPException(404, detail="Invoice not found.")
    invoice, state, version = row
    return reviewed(assess_invoice(invoice, prior_amounts(db, invoice)), state, version)


def live_assessments(db: Session, currency: Currency | None):
    query = invoices_with_latest_review().order_by(Invoice.id)
    if currency is not None:
        query = query.where(Invoice.currency == currency)
    history = VendorHistory()
    for invoice, state, version in db.execute(query.execution_options(yield_per=256)):
        if invoice.vendor_key is None:
            assessment = assess_invoice(invoice, prior_amounts(db, invoice))
        else:
            assessment = history.assess_next(invoice)
        yield assessment, state, version


@router.get("/review-queue", response_model=ReviewQueue, summary="List invoices in review priority order")
def review_queue(
    priority: PriorityFilter = "flagged",
    currency: Currency | None = None,
    source: Source = "live",
    review_state: Literal["all", "open", "escalated", "cleared"] = "all",
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
) -> ReviewQueue:
    """Rank by priority, then earliest due date and invoice ID. Counts cover all priorities
    in the selected currency and workflow state. Demo reviews are independent of SQLite.
    """
    if source == "demo":
        return demo_queue(priority=priority, currency=currency, review_state=review_state, limit=limit, offset=offset)

    counts = {level: 0 for level in PRIORITY_ORDER}
    total = 0

    def matching():
        nonlocal total
        # Apply workflow filters after assessment: even a cleared invoice belongs to its vendor's history.
        for result, state, version in live_assessments(db, currency):
            if review_state != "all" and review_state != state:
                continue
            counts[result.priority] += 1
            if priority == "all" or result.priority == priority or (priority == "flagged" and result.flags):
                total += 1
                yield result, state, version

    def sort_key(row):
        result = row[0]
        return PRIORITY_ORDER[result.priority], result.due_date, result.invoice_id

    page = nsmallest(offset + limit, matching(), key=sort_key)[offset:]
    return ReviewQueue(items=[reviewed(*row) for row in page], total=total, counts=counts,
                       limit=limit, offset=offset, source=source)
