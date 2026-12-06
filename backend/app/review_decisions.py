"""Record human review decisions and the risk evidence available at that moment."""
from datetime import datetime, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .auth import UserInfo, require_live_reader, require_reviewer
from .database import get_db
from .models import Invoice, InvoiceReviewEvent
from .review_examples import demo_history
from .risk import RiskAssessment, assess_invoice
from .risk_history import prior_amounts


router = APIRouter(prefix="/api/v1/invoices", tags=["Invoice review"])
ReviewState = Literal["open", "cleared", "escalated"]
Source = Literal["live", "demo"]


class ReviewDecision(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    state: ReviewState
    reviewer: str | None = Field(default=None, min_length=1, max_length=80, description="If supplied, must match the signed-in reviewer.")
    note: str = Field(min_length=1, max_length=1000)
    expected_version: int = Field(ge=0, strict=True)
    request_id: UUID


class ReviewEvent(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    version: int
    state: ReviewState
    reviewer: str
    reviewer_user_id: int | None = None
    note: str
    created_at: AwareDatetime
    request_id: UUID
    assessment: RiskAssessment


class ReviewHistory(BaseModel):
    invoice_id: int
    state: ReviewState
    version: int
    events: list[ReviewEvent]


@router.get("/{invoice_id}/reviews", response_model=ReviewHistory, summary="Read an invoice's review history", dependencies=[Depends(require_live_reader)])
def invoice_reviews(invoice_id: int, source: Source = "live", db: Session = Depends(get_db)):
    if source == "demo":
        history = demo_history(invoice_id)
        if history is None:
            raise HTTPException(404, detail="Demo invoice not found.")
        return history

    if db.get(Invoice, invoice_id) is None:
        raise HTTPException(404, detail="Invoice not found.")
    query = select(InvoiceReviewEvent).where(InvoiceReviewEvent.invoice_id == invoice_id)
    events = db.scalars(query.order_by(InvoiceReviewEvent.version.desc())).all()
    return ReviewHistory(
        invoice_id=invoice_id,
        state=events[0].state if events else "open",
        version=events[0].version if events else 0,
        events=[ReviewEvent.model_validate(event) for event in events],
    )


@router.post(
    "/{invoice_id}/reviews",
    response_model=ReviewEvent,
    status_code=201,
    summary="Record a review decision",
    responses={
        200: {"model": ReviewEvent, "description": "An identical request was already recorded."},
        403: {"description": "Demo reviews are read-only."},
        409: {"description": "Stale version, repeated state or conflicting request ID."},
    },
)
def record_review(
    invoice_id: int, payload: ReviewDecision, response: Response,
    source: Source = "live", db: Session = Depends(get_db), user: UserInfo = Depends(require_reviewer),
):
    """Submit the version shown in history and a UUID that is reused when retrying this decision."""
    if source == "demo":
        raise HTTPException(403, detail="Demo reviews are read-only.")

    if payload.reviewer is not None and payload.reviewer != user.username:
        raise HTTPException(403, detail="Review decisions use your signed-in account name.")

    with db.get_transaction() or db.begin():
        connection = db.connection()
        # Serialize the version check and append. SQLite does not support SELECT FOR UPDATE.
        if connection.dialect.name == "sqlite" and not connection.connection.driver_connection.in_transaction:
            connection.exec_driver_sql("BEGIN IMMEDIATE")
        invoice = db.scalar(select(Invoice).where(Invoice.id == invoice_id).with_for_update())
        if invoice is None:
            raise HTTPException(404, detail="Invoice not found.")

        events = select(InvoiceReviewEvent).where(InvoiceReviewEvent.invoice_id == invoice_id)
        request_id = str(payload.request_id)
        replay = db.scalar(events.where(InvoiceReviewEvent.request_id == request_id))
        if replay is not None:
            if (replay.version - 1, replay.state, replay.reviewer, replay.note) != (
                payload.expected_version, payload.state, user.username, payload.note,
            ):
                raise HTTPException(409, detail="This request ID was already used for a different decision.")
            response.status_code = 200
            return ReviewEvent.model_validate(replay)

        latest = db.scalar(events.order_by(InvoiceReviewEvent.version.desc()).limit(1))
        version, state = (latest.version, latest.state) if latest else (0, "open")
        if version != payload.expected_version:
            raise HTTPException(409, detail=f"Review is now at version {version}. Refresh the history and try again.")
        if state == payload.state:
            raise HTTPException(409, detail=f"The review is already {state}. Choose a different state.")

        assessment = assess_invoice(invoice, prior_amounts(db, invoice))
        event = InvoiceReviewEvent(
            invoice_id=invoice_id,
            version=version + 1,
            state=payload.state,
            reviewer=user.username,
            reviewer_user_id=user.id,
            note=payload.note,
            created_at=datetime.now(timezone.utc).isoformat(timespec="microseconds"),
            request_id=request_id,
            assessment=assessment.model_dump(mode="json"),
        )
        db.add(event)
        db.flush()
        return ReviewEvent.model_validate(event)
