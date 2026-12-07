"""Read-only facts for the assistant. Links are constructed by the application."""
from dataclasses import dataclass
import re

from fastapi import HTTPException
from sqlalchemy import func, select

from .demo_store import demo_detail, demo_queue
from .models import Invoice, SupportTicket
from .payment_scenarios import compare_offers
from .risk_api import invoice_risk
from .support import ticket_query


@dataclass(frozen=True)
class Fact:
    text: str
    title: str
    url: str


PRODUCT = (
    ("csv upload import preview header file import columns template format", "CSV intake", "/intake", (
        "Preview one UTF-8 CSV with invoice_number, vendor_name, amount_minor, currency and due_date as its header. The file limit is 1 MiB and 5,000 invoice rows.",
        "Enter amounts in whole paise or cents, choose INR, USD or EUR, and use a calendar date in YYYY-MM-DD format. Preview shows the line and reason for each rejected row.",
        "A reviewer or administrator can import valid rows after preview. Repeated vendor and invoice numbers in the file are rejected; previously saved matches are skipped on import.",
    )),
    ("risk flags flag flagged fraud explain priority threshold median vendor unusual history detection", "Review queue", "/review?source=demo", (
        "The review rules check the invoice amount against a currency threshold and the vendor's median in the same currency. One flag gives review priority; two give high priority.",
        "The vendor comparison needs at least three earlier invoices and checks whether the current amount is at least three times their median. A flag is a reason for a person to inspect the invoice.",
    )),
    ("payment pay payments fee fees save cheaper cost settlement deadline saving simulation compare transfer money", "Payment simulation", "/review?source=demo", (
        "Open an invoice, expand Compare payment options, and choose a settlement deadline from one to five days. NEXUS ranks eligible fictional providers by simulated fee.",
        "Estimated savings compares the lowest eligible fee with the fastest eligible option. The comparison uses the invoice currency and does not send money.",
    )),
    ("help ticket tickets support contact customer request issue reply service", "Support", "/support", (
        "Open Support to raise a request and follow its replies. Sign in to see the requests associated with your account.",
        "Use an invoice reference and a short description of the problem. Keep passwords and payment card details out of support messages.",
    )),
    ("login sign signin credentials password roles role access team account customer admin viewer employee permission permissions", "Account access", "/account", (
        "Sign in from Account. Administrators manage team access, reviewers can import invoices and record decisions, and viewers can inspect the staff workspace.",
        "Customers can use public product guidance and their own support requests. Private invoice evidence is available to authorized employees.",
    )),
    ("reviewer decision decisions history escalate escalation clear cleared reopen audit note", "Invoice review", "/review", (
        "A signed-in reviewer or administrator can clear, escalate or reopen an invoice. Enter a decision note and save it from the invoice details.",
        "Decision history records the signed-in reviewer, time, note and risk assessment available when the decision was made.",
    )),
    ("model machine learning score features benchmark evaluation risk lab", "Risk lab", "/risk-lab", (
        "The Risk lab explains model behavior using synthetic invoices. Check the evaluation and example evidence there before interpreting a score.",
    )),
)


def words(text):
    return set(re.findall(r"[a-z0-9]+", text.casefold()))


def product_facts(question):
    tokens = words(question)
    scored = sorted(((len(tokens & words(keywords)), index) for index, (keywords, *_) in enumerate(PRODUCT)), reverse=True)
    best = scored[0][0]
    if best == 0:
        return [Fact("I can help with invoice CSVs, risk flags, review decisions, simulated fees, access and support. Ask about one of those topics or select a demo invoice.", "NEXUS AI demo", "/review?source=demo")]
    facts = []
    for score, index in scored:
        if not score or score < best - 1:
            break
        _, title, url, statements = PRODUCT[index]
        facts.extend(Fact(text, title, url) for text in statements)
        if len(facts) >= 5:
            break
    return facts[:6]


def demo_summary():
    counts = demo_queue(priority="all", limit=0)["counts"]
    return [Fact(f"The synthetic store contains {sum(counts.values()):,} invoices. It has {counts['high']:,} high-priority, "
                 f"{counts['review']:,} review-priority and {counts['routine']:,} routine invoices.",
                 "Synthetic review queue", "/review?source=demo")]


def workspace_summary(db):
    rows = list(db.execute(select(Invoice.currency, func.count()).group_by(Invoice.currency).order_by(Invoice.currency)))
    total = sum(count for _, count in rows)
    breakdown = ", ".join(f"{count:,} in {currency}" for currency, count in rows)
    text = f"The workspace has {total:,} stored invoices." + (f" Counts by invoice currency are {breakdown}." if rows else "")
    return [Fact(text, "Workspace invoices", "/review?priority=all")]


def support_facts(db, user, ticket_id):
    # Use the same ownership predicate as Support. Keep messages, subjects and identity out of model input.
    query = ticket_query(user)
    if ticket_id is not None:
        state = db.scalar(query.with_only_columns(SupportTicket.status).where(SupportTicket.id == ticket_id))
        if state is None:
            raise HTTPException(404, "Ticket not found.")
        return [Fact(f"Ticket #{ticket_id} is {state}. Open Support to read its conversation.",
                     f"Ticket #{ticket_id}", f"/api/v1/support/tickets/{ticket_id}")]
    rows = db.execute(query.with_only_columns(SupportTicket.status, func.count()).group_by(SupportTicket.status))
    counts = dict(rows.all())
    return [Fact(f"Your support view has {counts.get('open', 0)} open and {counts.get('closed', 0)} closed tickets.",
                 "Support inbox", "/support")]


def invoice_facts(invoice_id, source, db, question, max_days):
    if source == "demo":
        record = demo_detail(invoice_id)
        if record is None:
            raise HTTPException(404, "The demo invoice does not exist.")
    else:
        record = invoice_risk(invoice_id, source="live", db=db).model_dump(mode="json")
    number, currency, amount = record["invoice_number"], record["currency"], record["amount_minor"]
    url = (f"/api/v1/invoices/{invoice_id}/risk?source=demo" if source == "demo"
           else f"/review?priority=all&invoice_id={invoice_id}")
    title = ("Demo invoice " if source == "demo" else "Workspace invoice ") + number
    tokens = words(question)
    if tokens & {"payment", "payments", "fee", "fees", "settlement", "savings", "cheapest", "deadline", "cheaper"}:
        quote = compare_offers(invoice_id, number, currency, amount, max_days)
        best = next(option for option in quote.options if option.name == quote.recommended)
        api = f"/api/v1/invoices/{invoice_id}/payment-scenario?source={source}&max_days={max_days}"
        facts = [Fact(f"With a {max_days}-day deadline for {number}, {best.name} has the lowest eligible simulated fee "
                 f"of {currency} {best.fee_minor / 100:,.2f}. It settles in {best.settlement_days} day(s). "
                 f"Estimated savings against {quote.baseline} are {currency} {quote.savings_minor / 100:,.2f}.",
                 "Invoice payment scenario", api)]
    else:
        facts = []
    facts.append(Fact(f"{number} is {currency} {amount / 100:,.2f}. Its risk priority is {record['priority']} "
                      f"and its review state is {record['review_state']}.", title, url))
    facts.extend(Fact(flag["title"] + ". " + flag["explanation"], title, url) for flag in record["flags"])
    if not record["flags"]:
        facts.append(Fact(f"No configured rule triggered for this invoice. The vendor baseline uses {record['history_count']} earlier {currency} invoice(s).", title, url))
    return facts
