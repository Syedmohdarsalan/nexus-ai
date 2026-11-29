from datetime import date

import pytest

from app.models import Invoice
from app.risk import POLICY_VERSION, assess_invoice


def invoice(amount, currency="USD"):
    return Invoice(
        id=7,
        invoice_number="INV-7",
        vendor_name="Demo Hosting",
        amount_minor=amount,
        currency=currency,
        due_date=date(2026, 12, 25),
    )


@pytest.mark.parametrize("currency,limit", [("INR", 50_000_000), ("USD", 1_000_000), ("EUR", 1_000_000)])
def test_currency_amount_threshold_is_inclusive(currency, limit):
    assert assess_invoice(invoice(limit - 1, currency), []).priority == "routine"
    result = assess_invoice(invoice(limit, currency), [])
    assert result.priority == "review"
    assert [flag.code for flag in result.flags] == ["high_amount"]
    assert result.flags[0].evidence.model_dump() == {"observed_minor": limit, "threshold_minor": limit}


def test_vendor_rule_needs_three_earlier_invoices_and_includes_equality():
    assert assess_invoice(invoice(300), [20, 100]).flags == []
    assert assess_invoice(invoice(299), [500, 100, 20]).flags == []
    result = assess_invoice(invoice(300), [500, 100, 20])
    assert [flag.code for flag in result.flags] == ["vendor_spike"]
    assert result.history_count == 3
    assert result.flags[0].evidence.median_minor == "100"


def test_half_cent_median_uses_first_whole_cent_that_reaches_three_times_baseline():
    history = [500, 101, 100, 1]
    assert assess_invoice(invoice(301), history).flags == []
    result = assess_invoice(invoice(302), history)
    flag = result.flags[0]
    assert flag.code == "vendor_spike"
    assert "USD 1.005" in flag.explanation
    assert flag.evidence.model_dump() == {
        "observed_minor": 302, "threshold_minor": 302, "median_minor": "100.5",
        "multiplier": 3, "history_count": 4,
    }


def test_two_flags_have_high_priority_and_a_versioned_policy():
    result = assess_invoice(invoice(1_000_000), [100_000, 333_333, 400_000])
    assert result.priority == "high"
    assert [flag.code for flag in result.flags] == ["high_amount", "vendor_spike"]
    assert result.policy_version == POLICY_VERSION


def test_baseline_uses_only_twenty_most_recent_amounts():
    # The first 20 have a median of 250. Adding the older values would lower it to 100.
    history = [100] * 10 + [400] * 10 + [100] * 30
    result = assess_invoice(invoice(600), history)
    assert result.history_count == 20
    assert result.priority == "routine"
