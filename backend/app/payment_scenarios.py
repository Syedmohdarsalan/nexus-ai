"""Compare fictional payment offers for one invoice using its original currency.

| Synthetic provider | Settlement days | Basis points | Fixed INR paise | Fixed USD cents | Fixed EUR cents |
| --- | ---: | ---: | ---: | ---: | ---: |
| Demo Express | 1 | 60 | 2,000 | 40 | 35 |
| Demo Standard | 2 | 30 | 1,000 | 25 | 20 |
| Demo Economy | 4 | 8 | 2,500 | 55 | 50 |

Each fee is the fixed amount plus the invoice amount times basis points divided by
10,000, rounded half-up to the nearest whole minor unit. Settlement days are fixed
elapsed-day assumptions. A provider qualifies if its days are within the inclusive
deadline. The comparison uses the fastest eligible provider as its baseline and
recommends the lowest eligible fee, breaking fee ties in favor of faster settlement.
Savings are the difference between the two simulated fees in the invoice currency.
The endpoint calculates quotes in memory and makes no submission to a provider.
"""
from dataclasses import dataclass
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from .auth import require_live_reader
from .database import get_db
from .demo_store import demo_detail
from .models import Invoice


router = APIRouter(prefix="/api/v1/invoices", tags=["Payment simulation"])
Currency = Literal["INR", "USD", "EUR"]


@dataclass(frozen=True)
class Provider:
    name: str
    days: int
    basis_points: int
    fixed_minor: dict[str, int]


PROVIDERS = (
    Provider("Demo Express", 1, 60, {"INR": 2_000, "USD": 40, "EUR": 35}),
    Provider("Demo Standard", 2, 30, {"INR": 1_000, "USD": 25, "EUR": 20}),
    Provider("Demo Economy", 4, 8, {"INR": 2_500, "USD": 55, "EUR": 50}),
)


class PaymentOption(BaseModel):
    name: str
    settlement_days: int
    fee_minor: int
    eligible: bool
    reason: str


class PaymentScenario(BaseModel):
    invoice_id: int
    invoice_number: str
    currency: Currency
    amount_minor: int
    max_days: int
    options: list[PaymentOption]
    recommended: str
    baseline: str
    savings_minor: int


def compare_offers(invoice_id: int, invoice_number: str, currency: Currency, amount_minor: int, max_days: int):
    options = []
    for provider in PROVIDERS:
        fee = provider.fixed_minor[currency] + (amount_minor * provider.basis_points + 5_000) // 10_000
        eligible = provider.days <= max_days
        days = "1 day" if provider.days == 1 else f"{provider.days} days"
        relation = "within" if eligible else "beyond"
        options.append(PaymentOption(
            name=provider.name,
            settlement_days=provider.days,
            fee_minor=fee,
            eligible=eligible,
            reason=f"Settles in {days}, {relation} the {max_days}-day limit.",
        ))

    eligible_options = [option for option in options if option.eligible]
    # The one-day offer qualifies for every supported deadline.
    baseline = min(eligible_options, key=lambda option: (option.settlement_days, option.fee_minor, option.name))
    best = min(eligible_options, key=lambda option: (option.fee_minor, option.settlement_days, option.name))
    return PaymentScenario(
        invoice_id=invoice_id, invoice_number=invoice_number, currency=currency, amount_minor=amount_minor,
        max_days=max_days, options=options, recommended=best.name, baseline=baseline.name,
        savings_minor=baseline.fee_minor - best.fee_minor,
    )


@router.get("/{invoice_id}/payment-scenario", response_model=PaymentScenario,
            summary="Compare simulated payment fees and settlement times", description=__doc__,
            dependencies=[Depends(require_live_reader)])
def payment_scenario(
    invoice_id: Annotated[int, Path(ge=1, le=2**63 - 1)],
    source: Literal["live", "demo"] = "live",
    max_days: Annotated[int, Query(ge=1, le=5)] = 3,
    db: Session = Depends(get_db),
):
    if source == "demo":
        demo = demo_detail(invoice_id)
        if demo is None:
            raise HTTPException(404, "Demo invoice not found.")
        return compare_offers(invoice_id, demo["invoice_number"], demo["currency"], demo["amount_minor"], max_days)
    invoice = db.get(Invoice, invoice_id)
    if invoice is None:
        raise HTTPException(404, "Invoice not found.")
    return compare_offers(invoice.id, invoice.invoice_number, invoice.currency, invoice.amount_minor, max_days)
