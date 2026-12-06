import secrets

import pytest
from sqlalchemy import event

from app.database import get_db
from app.main import app
from app.payment_scenarios import compare_offers


INVOICES = "/api/v1/invoices"


def scenario_url(invoice_id):
    return f"{INVOICES}/{invoice_id}/payment-scenario"


def option_fees(report):
    return {row["name"]: row["fee_minor"] for row in report["options"]}


def test_half_up_rounding_and_currency_specific_fixed_fees():
    for amount, express_fee in [(249, 41), (250, 42), (251, 42)]:
        quote = compare_offers(1, "A", "USD", amount, 3)
        assert quote.options[0].fee_minor == express_fee
    for amount, standard_fee in [(499, 21), (500, 22), (501, 22)]:
        quote = compare_offers(1, "A", "EUR", amount, 3)
        assert quote.options[1].fee_minor == standard_fee
    quote = compare_offers(1, "A", "INR", 1, 5)
    assert [row.fee_minor for row in quote.options] == [2000, 1000, 2500]
    assert quote.recommended == "Demo Standard"


@pytest.mark.parametrize("days,eligible,recommended,savings", [
    (1, [True, False, False], "Demo Express", 0),
    (2, [True, True, False], "Demo Standard", 286000),
    (3, [True, True, False], "Demo Standard", 286000),
    (4, [True, True, True], "Demo Economy", 493500),
    (5, [True, True, True], "Demo Economy", 493500),
])
def test_inr_deadline_is_inclusive_and_savings_use_fastest_eligible_baseline(days, eligible, recommended, savings):
    report = compare_offers(5, "INV-105", "INR", 95_000_000, days)
    assert [row.eligible for row in report.options] == eligible
    assert [row.fee_minor for row in report.options] == [572000, 286000, 78500]
    assert all(f"{days}-day limit" in row.reason for row in report.options)
    assert all("beyond" in row.reason for row in report.options if not row.eligible)
    assert (report.baseline, report.recommended, report.savings_minor) == ("Demo Express", recommended, savings)


def test_lowest_fee_tie_favors_faster_settlement():
    result = compare_offers(1, "A", "USD", 13600, 5)
    assert result.options[1].fee_minor == result.options[2].fee_minor == 66
    assert result.recommended == "Demo Standard"


def test_anonymous_demo_quotes_are_deterministic_and_independent_of_live_store(anonymous_client, monkeypatch):
    url = scenario_url(10)
    assert anonymous_client.get(url).status_code == 401
    assert anonymous_client.get(scenario_url(99000)).status_code == 401
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: None)
    report = anonymous_client.get(url, params={"source": "demo"}).json()
    assert report == anonymous_client.get(url, params={"source": "demo", "max_days": 3}).json()
    assert (report["invoice_number"], report["amount_minor"], report["currency"]) == ("NOR-2304", 1845000, "USD")
    assert option_fees(report) == {"Demo Express": 11110, "Demo Standard": 5560, "Demo Economy": 1531}
    assert (report["baseline"], report["recommended"], report["savings_minor"]) == ("Demo Express", "Demo Standard", 5550)
    longer = anonymous_client.get(url, params={"source": "demo", "max_days": 4}).json()
    assert (longer["recommended"], longer["savings_minor"]) == ("Demo Economy", 9579)
    assert anonymous_client.get(scenario_url(99000), params={"source": "demo"}).status_code == 404
    for deadline in [0, 6, "tomorrow"]:
        assert anonymous_client.get(url, params={"source": "demo", "max_days": deadline}).status_code == 422


def test_live_viewer_can_compare_without_changing_invoices_or_recording_decisions(client):
    invoice = client.post(INVOICES, json={
        "invoice_number": "INV-105", "vendor_name": "Unknown Vendor", "currency": "INR",
        "amount_minor": 95_000_000, "due_date": "2026-12-25",
    }).json()
    invoice_id = invoice["id"]
    viewer = {"username": "Finance.Viewer", "password": secrets.token_urlsafe(24)}
    assert client.post("/api/v1/auth/users", json={**viewer, "role": "viewer"}).status_code == 201
    assert client.post("/api/v1/auth/login", json=viewer).status_code == 200
    scope = app.dependency_overrides[get_db]()
    db = next(scope)
    engine = db.get_bind()
    statements = []

    def capture(connection, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", capture)
    try:
        url = scenario_url(invoice_id)
        live = client.get(url)
        assert live.status_code == 200
        report = live.json()
        assert report["invoice_number"] == "INV-105" and report["savings_minor"] == 286000
        assert report == client.get(url, params={"source": "live"}).json()
        assert client.get(url, params={"source": "demo"}).json()["invoice_number"] == "NOR-2301"
        assert client.get(scenario_url(999999)).status_code == 404
        assert client.get(url, params={"source": "other"}).status_code == 422
        assert client.get(f"{INVOICES}/{invoice_id}").json() == invoice
        assert client.get(f"{INVOICES}/{invoice_id}/reviews").json()["events"] == []
    finally:
        event.remove(engine, "before_cursor_execute", capture)
        scope.close()
    assert statements and all(sql.lstrip().upper().startswith("SELECT") for sql in statements)
