"""Incremental, per-database cache of invoice risk assessments for the review queue.

Invoices are append-only (the API creates them and never edits or deletes them), and an
assessment depends only on the invoice and earlier invoices. So each assessment is computed
once, and a queue request only assesses invoices added since the previous request.
If the stored invoices no longer match what was cached (for example after a restore or a
manual edit that removed rows), the cache is rebuilt.
"""
from dataclasses import dataclass, field
from threading import Lock
from weakref import WeakKeyDictionary

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from .models import Invoice, InvoiceReviewEvent
from .risk import RiskAssessment, assess_invoice
from .risk_history import VendorHistory, prior_amounts


@dataclass
class _Snapshot:
    last_id: int = 0
    count: int = 0
    history: VendorHistory = field(default_factory=VendorHistory)
    assessments: list[RiskAssessment] = field(default_factory=list)


_snapshots: "WeakKeyDictionary[object, _Snapshot]" = WeakKeyDictionary()
_lock = Lock()


def _extend(db: Session, snapshot: _Snapshot) -> None:
    query = select(Invoice).where(Invoice.id > snapshot.last_id).order_by(Invoice.id)
    for invoice in db.scalars(query.execution_options(yield_per=512)):
        if invoice.vendor_key is None:
            assessment = assess_invoice(invoice, prior_amounts(db, invoice))
        else:
            assessment = snapshot.history.assess_next(invoice)
        snapshot.assessments.append(assessment)
        snapshot.last_id = invoice.id
        snapshot.count += 1


def cached_assessments(db: Session) -> list[RiskAssessment]:
    """Return every live assessment in intake order. The list must be treated as read-only."""
    bind = db.get_bind()
    with _lock:
        snapshot = _snapshots.get(bind)
        if snapshot is not None:
            seen = db.scalar(select(func.count(Invoice.id)).where(Invoice.id <= snapshot.last_id))
            if seen != snapshot.count:
                snapshot = None
        if snapshot is None:
            snapshot = _Snapshot()
            _snapshots[bind] = snapshot
        _extend(db, snapshot)
        return list(snapshot.assessments)


def latest_review_states(db: Session) -> dict[int, tuple[str, int]]:
    """Latest workflow state and version for each invoice that has a decision."""
    latest = (select(InvoiceReviewEvent.invoice_id, func.max(InvoiceReviewEvent.version).label("version"))
              .group_by(InvoiceReviewEvent.invoice_id).subquery())
    query = select(InvoiceReviewEvent.invoice_id, InvoiceReviewEvent.state, InvoiceReviewEvent.version).join(
        latest, and_(InvoiceReviewEvent.invoice_id == latest.c.invoice_id,
                     InvoiceReviewEvent.version == latest.c.version))
    return {invoice_id: (state, version) for invoice_id, state, version in db.execute(query)}
