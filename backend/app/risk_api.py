"""Read-only risk assessments and a prioritized invoice review queue."""
from collections import defaultdict, deque
from collections.abc import Iterable, Iterator
from heapq import nsmallest
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from .database import get_db
from .models import Invoice, invoice_identity
from .review_demo import demo_invoices
from .risk import HISTORY_LIMIT, RiskAssessment, RiskPriority, assess_invoice

router = APIRouter(prefix="/api/v1", tags=["Invoice review"])
Source = Literal["live", "demo"]
PriorityFilter = Literal["flagged", "all", "high", "review", "routine"]
Currency = Literal["INR", "USD", "EUR"]
PRIORITY_ORDER = {"high": 0, "review": 1, "routine": 2}


class ReviewQueue(BaseModel):
    items: list[RiskAssessment]
    total: int
    counts: dict[RiskPriority, int]
    limit: int
    offset: int
    source: Source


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
def invoice_risk(invoice_id: int, source: Source = "live", db: Session = Depends(get_db)) -> RiskAssessment:
    """Compare the amount with the demo policy and the vendor's earlier invoices in the same currency."""
    if source == "demo":
        for result in assess_in_intake_order(demo_invoices(), db):
            if result.invoice_id == invoice_id:
                return result
        raise HTTPException(404, detail="Demo invoice not found.")

    invoice = db.get(Invoice, invoice_id)
    if invoice is None:
        raise HTTPException(404, detail="Invoice not found.")
    return assess_invoice(invoice, prior_amounts(db, invoice))


def assess_in_intake_order(invoices: Iterable[Invoice], db: Session) -> Iterator[RiskAssessment]:
    # Keep at most 20 amounts per vendor and currency. Normal invoice batches are
    # read in one query. Only aliases retained by the migration need a separate lookup.
    histories: dict[tuple[str, str], deque[int]] = defaultdict(lambda: deque(maxlen=HISTORY_LIMIT))
    for invoice in invoices:
        if invoice.vendor_key is None:
            yield assess_invoice(invoice, prior_amounts(db, invoice))
            continue
        history = histories[invoice.vendor_key, invoice.currency]
        result = assess_invoice(invoice, list(history))
        history.appendleft(invoice.amount_minor)
        yield result


@router.get("/review-queue", response_model=ReviewQueue, summary="List invoices in review priority order")
def review_queue(
    priority: PriorityFilter = "flagged",
    currency: Currency | None = None,
    source: Source = "live",
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
) -> ReviewQueue:
    """Rank by priority, then earliest due date and invoice ID. Counts cover all priorities
    in the selected currency. Demo invoices are synthetic and independent of the local database.
    """
    if source == "demo":
        invoices = (row for row in demo_invoices() if currency is None or row.currency == currency)
    else:
        query = select(Invoice).order_by(Invoice.id)
        if currency is not None:
            query = query.where(Invoice.currency == currency)
        invoices = db.scalars(query.execution_options(yield_per=256))

    counts = {level: 0 for level in PRIORITY_ORDER}

    def matching():
        for result in assess_in_intake_order(invoices, db):
            counts[result.priority] += 1
            if priority == "all" or result.priority == priority or (priority == "flagged" and result.flags):
                yield result

    def sort_key(result: RiskAssessment):
        return PRIORITY_ORDER[result.priority], result.due_date, result.invoice_id

    page = nsmallest(offset + limit, matching(), key=sort_key)[offset:]
    if priority == "all":
        total = sum(counts.values())
    elif priority == "flagged":
        total = counts["high"] + counts["review"]
    else:
        total = counts[priority]
    return ReviewQueue(items=page, total=total, counts=counts, limit=limit, offset=offset, source=source)
