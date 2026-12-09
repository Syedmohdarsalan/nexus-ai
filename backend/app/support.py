"""Customer support conversations with owner-scoped reads and employee responses."""
from datetime import datetime, timezone
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .auth import UserInfo, require_authenticated
from .auth_security import lock_writes, require_csrf
from .database import get_db
from .models import SupportMessage, SupportTicket, UserAccount

router = APIRouter(prefix="/api/v1/support/tickets", tags=["Customer support"])
TicketState = Literal["open", "closed"]


class Reply(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    message: str = Field(min_length=1, max_length=4000)
    request_id: UUID = Field(default_factory=uuid4)


class NewTicket(Reply):
    subject: str = Field(min_length=1, max_length=160)


class StatusChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: TicketState


def utc_now() -> str:
    # The same fixed-width form as review decisions, so text order matches time order.
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def support_user(request: Request, db: Session = Depends(get_db)) -> UserInfo:
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        require_csrf(request)
        lock_writes(db)
    user = require_authenticated(request, db)
    if user.role == "viewer":
        raise HTTPException(403, "Support is available to customers, reviewers and administrators.")
    return user


def ticket_query(user):
    query = select(SupportTicket, UserAccount.username).join(UserAccount, UserAccount.id == SupportTicket.customer_id)
    return query.where(SupportTicket.customer_id == user.id) if user.role == "customer" else query


def ticket_row(db, user, ticket_id):
    row = db.execute(ticket_query(user).where(SupportTicket.id == ticket_id)).one_or_none()
    if row is None:
        raise HTTPException(404, "Ticket not found.")
    return row


def summary(ticket, customer):
    return {"id": ticket.id, "subject": ticket.subject, "customer": customer, "status": ticket.status,
            "created_at": ticket.created_at, "updated_at": ticket.updated_at}


def conversation(db, ticket, customer):
    rows = db.execute(select(SupportMessage, UserAccount.username).join(UserAccount, UserAccount.id == SupportMessage.author_id)
                      .where(SupportMessage.ticket_id == ticket.id).order_by(SupportMessage.id))
    return {**summary(ticket, customer), "messages": [
        {"id": message.id, "author": author, "author_role": message.author_role, "message": message.body,
         "created_at": message.created_at} for message, author in rows
    ]}


def append_message(db, ticket, user, payload, stamp):
    db.add(SupportMessage(ticket_id=ticket.id, author_id=user.id, author_role=user.role, body=payload.message,
                          request_id=str(payload.request_id), created_at=stamp))
    ticket.updated_at = stamp
    db.flush()


@router.get("")
def list_tickets(status: TicketState | None = None, limit: int = Query(25, ge=1, le=100),
                 offset: int = Query(0, ge=0), user: UserInfo = Depends(support_user), db: Session = Depends(get_db)):
    query = ticket_query(user)
    if status:
        query = query.where(SupportTicket.status == status)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.execute(query.order_by(SupportTicket.updated_at.desc(), SupportTicket.id.desc()).limit(limit).offset(offset))
    return {"total": total, "limit": limit, "offset": offset, "items": [summary(*row) for row in rows]}


@router.get("/{ticket_id}")
def read_ticket(ticket_id: int, user: UserInfo = Depends(support_user), db: Session = Depends(get_db)):
    return conversation(db, *ticket_row(db, user, ticket_id))


@router.post("", status_code=201)
def create_ticket(payload: NewTicket, response: Response, user: UserInfo = Depends(support_user), db: Session = Depends(get_db)):
    if user.role != "customer":
        raise HTTPException(403, "Use a customer account to open a support ticket.")
    ticket = db.scalar(select(SupportTicket).where(SupportTicket.customer_id == user.id,
                                                   SupportTicket.request_id == str(payload.request_id)))
    if ticket:
        initial = db.scalar(select(SupportMessage.body).where(SupportMessage.ticket_id == ticket.id).order_by(SupportMessage.id).limit(1))
        if (ticket.subject, initial) != (payload.subject, payload.message):
            raise HTTPException(409, "This request ID was already used for another ticket.")
        response.status_code = 200
    else:
        stamp = utc_now()
        ticket = SupportTicket(customer_id=user.id, subject=payload.subject, status="open", request_id=str(payload.request_id),
                               created_at=stamp, updated_at=stamp)
        db.add(ticket)
        db.flush()
        append_message(db, ticket, user, payload, stamp)
    result = conversation(db, ticket, user.username)
    db.commit()
    return result


@router.post("/{ticket_id}/replies", status_code=201)
def reply_to_ticket(ticket_id: int, payload: Reply, response: Response, user: UserInfo = Depends(support_user),
                    db: Session = Depends(get_db)):
    ticket, customer = ticket_row(db, user, ticket_id)
    prior = db.scalar(select(SupportMessage).where(SupportMessage.ticket_id == ticket.id, SupportMessage.author_id == user.id,
                                                   SupportMessage.request_id == str(payload.request_id)))
    if prior:
        if prior.body != payload.message:
            raise HTTPException(409, "This request ID was already used for another message.")
        response.status_code = 200
    elif ticket.status == "closed":
        raise HTTPException(409, "This ticket is closed.")
    else:
        append_message(db, ticket, user, payload, utc_now())
    result = conversation(db, ticket, customer)
    db.commit()
    return result


@router.patch("/{ticket_id}")
def update_status(ticket_id: int, payload: StatusChange, user: UserInfo = Depends(support_user),
                  db: Session = Depends(get_db)):
    ticket, customer = ticket_row(db, user, ticket_id)
    if user.role == "customer":
        raise HTTPException(403, "Only support staff can change ticket status.")
    if ticket.status != payload.status:
        ticket.status = payload.status
        ticket.updated_at = utc_now()
    result = conversation(db, ticket, customer)
    db.commit()
    return result
