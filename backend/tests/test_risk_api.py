from contextlib import contextmanager

import pytest
from sqlalchemy import text

from app.database import get_db


INVOICES = "/api/v1/invoices"
QUEUE = "/api/v1/review-queue"
HEADER = "invoice_number,vendor_name,amount_minor,currency,due_date\n"


def create_invoice(client, number, amount, vendor="Acme", currency="USD", due="2028-06-15"):
    response = client.post(INVOICES, json={
        "invoice_number": number, "vendor_name": vendor, "amount_minor": amount,
        "currency": currency, "due_date": due,
    })
    assert response.status_code == 201, response.text
    return response.json()


def assessment(client, invoice_id, **params):
    response = client.get(f"{INVOICES}/{invoice_id}/risk", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def flag_codes(risk):
    return {flag["code"] for flag in risk["flags"]}


@pytest.mark.parametrize("currency,threshold", [("INR", 50_000_000), ("USD", 1_000_000), ("EUR", 1_000_000)])
def test_high_amount_starts_at_each_currency_threshold(client, currency, threshold):
    below = create_invoice(client, "B", threshold - 1, currency=currency)
    boundary = create_invoice(client, "T", threshold, currency=currency)
    assert flag_codes(assessment(client, below["id"])) == set()
    risk = assessment(client, boundary["id"])
    assert risk["invoice_id"] == boundary["id"]
    for field in ("invoice_number", "vendor_name", "amount_minor", "currency", "due_date"):
        assert risk[field] == boundary[field]
    assert risk["priority"] == "review"
    assert risk["history_count"] == 1
    assert risk["policy_version"]
    assert flag_codes(risk) == {"high_amount"}
    assert client.get(f"{INVOICES}/{boundary['id']}").json() == boundary


def test_vendor_spike_requires_three_matching_earlier_invoices(client):
    create_invoice(client, "A", 100, vendor="Straße")
    create_invoice(client, "B", 100, vendor=" STRASSE ")
    create_invoice(client, "C", 100, vendor="Other Corp")
    create_invoice(client, "D", 100, vendor="Straße", currency="EUR")
    original = create_invoice(client, "E", 300, vendor="strasse")
    before = assessment(client, original["id"])
    assert before["history_count"] == 2
    assert before["priority"] == "routine"
    assert flag_codes(before) == set()

    uploaded = HEADER + "F,STRASSE,300,USD,2024-01-01\n"
    response = client.post(f"{INVOICES}/import", files={"file": ("new.csv", uploaded, "text/csv")})
    assert response.status_code == 200
    risk = assessment(client, response.json()["imported_invoices"][0]["id"])
    assert risk["history_count"] == 3
    assert risk["priority"] == "review"
    assert flag_codes(risk) == {"vendor_spike"}
    assert assessment(client, original["id"]) == before


@pytest.mark.parametrize("amount,flags", [(301, set()), (302, {"vendor_spike"})])
def test_even_history_median_keeps_half_minor_units(client, amount, flags):
    for i, previous in enumerate([100, 101, 100, 101]):
        create_invoice(client, f"H{i}", previous)
    invoice = create_invoice(client, "TARGET", amount)
    assert flag_codes(assessment(client, invoice["id"])) == flags


def test_lookback_uses_only_twenty_most_recent_earlier_ids(client):
    previous = [100] * 20 + [1000] * 20
    content = HEADER + "".join(f"H{i},Acme,{v},USD,2028-02-01\n" for i, v in enumerate(previous))
    uploaded = client.post(f"{INVOICES}/import", files={"file": ("history.csv", content, "text/csv")})
    assert uploaded.status_code == 200
    invoice = create_invoice(client, "TARGET", 2900, due="2024-01-01")
    risk = assessment(client, invoice["id"])
    assert risk["history_count"] == 20
    assert flag_codes(risk) == set()


def test_legacy_alias_uses_its_canonical_cutoff_and_never_inflates_history(client):
    for number in ("A", "B", "C"):
        create_invoice(client, number, 100)
    canonical = create_invoice(client, "TARGET", 400)
    next_invoice = create_invoice(client, "D", 50)
    # Older spelling variants retained by the identity migration have null normalized keys.
    with contextmanager(client.app.dependency_overrides[get_db])() as db:
        alias_id = db.execute(text("""
            INSERT INTO invoices (invoice_number, vendor_name, amount_minor, currency, due_date, status)
            VALUES ('target', 'ACME', 400, 'USD', '2028-06-15', 'pending_review') RETURNING id
        """)).scalar_one()
        db.commit()
    alias = assessment(client, alias_id)
    assert alias["invoice_id"] == alias_id
    assert alias["history_count"] == assessment(client, canonical["id"])["history_count"] == 3
    assert flag_codes(alias) == {"vendor_spike"}
    assert assessment(client, next_invoice["id"])["history_count"] == 4
    future = create_invoice(client, "F", 100)
    assert assessment(client, future["id"])["history_count"] == 5


def test_unknown_invoice_has_no_risk_assessment(client):
    assert client.get(f"{INVOICES}/10000/risk").status_code == 404
