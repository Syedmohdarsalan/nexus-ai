"""Explainable review rules for stored invoices, using integer minor currency units."""
from collections.abc import Sequence
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from .models import Invoice


POLICY_VERSION = "1.0"
HISTORY_LIMIT = 20
MIN_HISTORY = 3
SPIKE_MULTIPLIER = 3
HIGH_AMOUNT_LIMITS = {"INR": 50_000_000, "USD": 1_000_000, "EUR": 1_000_000}
RiskPriority = Literal["routine", "review", "high"]


class AmountEvidence(BaseModel):
    observed_minor: int
    threshold_minor: int = Field(description="Smallest whole minor-unit amount that triggers this rule.")


class VendorSpikeEvidence(AmountEvidence):
    median_minor: str = Field(description="Exact median in minor units, including half units when applicable.")
    multiplier: int
    history_count: int


class RiskFlag(BaseModel):
    code: Literal["high_amount", "vendor_spike"]
    title: str
    explanation: str
    evidence: VendorSpikeEvidence | AmountEvidence


class RiskAssessment(BaseModel):
    invoice_id: int
    invoice_number: str
    vendor_name: str
    amount_minor: int
    currency: Literal["INR", "USD", "EUR"]
    due_date: date
    priority: RiskPriority
    flags: list[RiskFlag]
    history_count: int = Field(description="Number of earlier same-vendor, same-currency invoices considered.")
    history_required: int = Field(default=MIN_HISTORY, description="Minimum earlier invoices needed for the vendor comparison.")
    policy_version: str


def _money(currency: str, minor: int) -> str:
    major, cents = divmod(minor, 100)
    return f"{currency} {major:,}.{cents:02d}"


def assess_invoice(invoice: Invoice, history: Sequence[int]) -> RiskAssessment:
    """Assess one invoice. History contains earlier canonical amounts, most recent first."""
    currency = invoice.currency
    observed = invoice.amount_minor
    flags: list[RiskFlag] = []
    amount_limit = HIGH_AMOUNT_LIMITS[currency]
    if observed >= amount_limit:
        flags.append(RiskFlag(
            code="high_amount",
            title="High invoice amount",
            explanation=f"{_money(currency, observed)} meets the review threshold of {_money(currency, amount_limit)}.",
            evidence=AmountEvidence(observed_minor=observed, threshold_minor=amount_limit),
        ))

    amounts = sorted(history[:HISTORY_LIMIT])
    count = len(amounts)
    if count >= MIN_HISTORY:
        # Adding the two middle values preserves half-unit medians without floating point.
        twice_median = amounts[(count - 1) // 2] + amounts[count // 2]
        threshold = (SPIKE_MULTIPLIER * twice_median + 1) // 2
        if observed >= threshold:
            whole, half = divmod(twice_median, 2)
            median_money = _money(currency, whole) + ("5" if half else "")
            flags.append(RiskFlag(
                code="vendor_spike",
                title="Above the vendor's usual amount",
                explanation=(
                    f"{_money(currency, observed)} is at least {SPIKE_MULTIPLIER} times this vendor's "
                    f"median of {median_money} across {count} earlier {currency} invoices."
                ),
                evidence=VendorSpikeEvidence(
                    observed_minor=observed,
                    threshold_minor=threshold,
                    median_minor=f"{whole}.5" if half else str(whole),
                    multiplier=SPIKE_MULTIPLIER,
                    history_count=count,
                ),
            ))

    priority: RiskPriority = "routine"
    if flags:
        priority = "review" if len(flags) == 1 else "high"
    return RiskAssessment(
        invoice_id=invoice.id,
        invoice_number=invoice.invoice_number,
        vendor_name=invoice.vendor_name,
        amount_minor=observed,
        currency=currency,
        due_date=invoice.due_date,
        priority=priority,
        flags=flags,
        history_count=count,
        policy_version=POLICY_VERSION,
    )
