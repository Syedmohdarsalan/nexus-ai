"""Grounded, read-only answers from documented workflows, demo data or authorized invoices."""
import re
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from . import assistant_agent, assistant_local
from .assistant_evidence import demo_summary, invoice_facts, product_facts, support_facts, workspace_summary
from .auth import require_authenticated, require_reader
from .auth_security import require_csrf
from .database import get_db
from .demo_store import demo_id_for_number

router = APIRouter(prefix="/api/v1/assistant", tags=["NEXUS assistant"])
Scope = Literal["product", "demo", "workspace", "support"]
# The demo invoice the walkthrough and suggested question use.
SHOWCASE_INVOICE = "NOR-2304"


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=3, max_length=600)
    scope: Scope = "product"
    invoice_id: int | None = Field(default=None, ge=1, le=2**53 - 1, strict=True)
    ticket_id: int | None = Field(default=None, ge=1, le=2**53 - 1, strict=True)
    max_days: int | None = Field(default=None, ge=1, le=5, strict=True)


class Source(BaseModel):
    title: str
    url: str


class Answer(BaseModel):
    scope: Scope
    answer: str
    mode: Literal["agent", "local_model", "evidence"]
    model: str | None
    sources: list[Source]


@router.get("/status")
def status():
    ready = assistant_local.available()
    if assistant_agent.enabled():
        return {"available": True, "model": "Claude", "engine": "agent", "fallback": "evidence", "local_only": False}
    return {"available": ready, "model": assistant_local.MODEL_NAME if ready else None, "engine": "local" if ready else "evidence",
            "fallback": "evidence", "local_only": True}


@router.post("/ask", response_model=Answer, dependencies=[Depends(require_csrf)])
def ask(payload: Question, request: Request, db: Session = Depends(get_db)):
    scope, question, invoice_id = payload.scope, payload.question, payload.invoice_id
    if scope == "workspace":
        require_reader(request, db)
    if scope in ("product", "support") and invoice_id is not None:
        raise HTTPException(422, "Select the demo or workspace context to inspect an invoice.")
    if payload.ticket_id is not None and scope != "support":
        raise HTTPException(422, "Select Support to inspect a ticket.")
    showcase = re.search(rf"\b{re.escape(SHOWCASE_INVOICE)}\b", question, re.I)
    if showcase and invoice_id is None and scope in ("product", "demo"):
        found = demo_id_for_number(SHOWCASE_INVOICE)
        if found is not None:
            scope, invoice_id = "demo", found
    user = None
    if scope == "support":
        user = require_authenticated(request, db)
        if user.role == "viewer":
            raise HTTPException(403, "Support is available to customers, reviewers and administrators.")
        facts = support_facts(db, user, payload.ticket_id)
    elif invoice_id is not None:
        requested_days = re.search(r"\b([1-5])[- ]?days?\b", question, re.I)
        days = payload.max_days or (int(requested_days.group(1)) if requested_days else 3)
        facts = invoice_facts(invoice_id, scope, db, question, days)
    elif scope == "demo":
        facts = demo_summary()
    elif scope == "workspace":
        facts = workspace_summary(db)
    else:
        facts = product_facts(question)

    if assistant_agent.enabled():
        tools = assistant_agent.build_tools(
            product=product_facts,
            demo=demo_summary if scope in ("product", "demo") else None,
            workspace=(lambda: workspace_summary(db)) if scope == "workspace" else None,
            invoice=(lambda days: invoice_facts(invoice_id, scope, db, question + " payment", days))
            if invoice_id is not None else None,
            support=(lambda: support_facts(db, user, payload.ticket_id)) if scope == "support" else None,
        )
        result = assistant_agent.answer(question, tools)
        if result is not None:
            text, cited = result
            sources = list(dict.fromkeys((fact.title, fact.url) for fact in cited))
            return Answer(scope=scope, answer=text, mode="agent", model=assistant_agent.MODEL,
                          sources=[Source(title=title, url=url) for title, url in sources])

    selected = assistant_local.select_facts(question, facts)
    # Preserve the primary answer even if a small model selects only supporting detail.
    chosen = list(dict.fromkeys([facts[0], *selected])) if selected else facts[:3]
    sources = list(dict.fromkeys((fact.title, fact.url) for fact in chosen))
    return Answer(scope=scope, answer="\n\n".join(fact.text for fact in chosen),
                  mode="local_model" if selected else "evidence", model=assistant_local.MODEL_NAME if selected else None,
                  sources=[Source(title=title, url=url) for title, url in sources])
