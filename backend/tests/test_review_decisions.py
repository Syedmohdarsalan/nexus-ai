from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app import database
from app.main import app
from app.risk import HIGH_AMOUNT_LIMITS


INVOICES = "/api/v1/invoices"
QUEUE = "/api/v1/review-queue"


def create_invoice(client, number="R-001", amount=1_000_000, currency="USD"):
    response = client.post(INVOICES, json={
        "invoice_number": number, "vendor_name": "Demo Services", "amount_minor": amount,
        "currency": currency, "due_date": "2028-08-01",
    })
    assert response.status_code == 201, response.text
    return response.json()


def decision(state="cleared", version=0):
    return {
        "state": state, "reviewer": "Isha.Khan", "note": "Matched the signed purchase order.",
        "expected_version": version, "request_id": str(uuid4()),
    }


def review_url(invoice_id):
    return f"{INVOICES}/{invoice_id}/reviews"


def queue(client, **params):
    response = client.get(QUEUE, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_review_timeline_freezes_risk_and_leaves_invoice_untouched(client, monkeypatch):
    invoice = create_invoice(client)
    url = review_url(invoice["id"])
    assert client.get(url).json() == {"invoice_id": invoice["id"], "state": "open", "version": 0, "events": []}
    risk_url = f"{INVOICES}/{invoice['id']}/risk"
    observed = client.get(risk_url).json()
    snapshot = {k: v for k, v in observed.items() if k not in {"review_state", "review_version"}}

    first = decision("escalated")
    response = client.post(url, json=first)
    assert response.status_code == 201, response.text
    first_event = response.json()
    assert first_event["version"] == 1 and first_event["assessment"] == snapshot
    for field in ("request_id", "state", "note", "reviewer"):
        assert first_event[field] == first[field]
    created_at = datetime.fromisoformat(first_event["created_at"])
    assert created_at.utcoffset() == timedelta(0)

    # A later policy change alters live screening but must not rewrite past evidence.
    monkeypatch.setitem(HIGH_AMOUNT_LIMITS, "USD", 2_000_000)
    assert client.get(risk_url).json()["flags"] == []
    cleared = client.post(url, json=decision("cleared", 1))
    assert cleared.status_code == 201
    reopened = client.post(url, json=decision("open", 2))
    assert reopened.status_code == 201
    history = client.get(url).json()
    assert history["state"] == "open" and history["version"] == 3
    assert history["events"] == [reopened.json(), cleared.json(), first_event]
    assert history["events"][1]["assessment"]["flags"] == []
    dates = [datetime.fromisoformat(event["created_at"]) for event in history["events"]]
    assert dates == sorted(dates, reverse=True)
    assert client.get(f"{INVOICES}/{invoice['id']}").json() == invoice

    replay = client.post(url, json=first)
    assert replay.status_code == 200 and replay.json() == first_event
    assert client.get(url).json() == history


def test_conflicts_leave_history_unchanged_and_request_ids_are_scoped_to_invoice(client):
    left = review_url(create_invoice(client, "A")["id"])
    right = review_url(create_invoice(client, "B")["id"])
    original = decision("escalated")
    assert client.post(left, json=decision("open")).status_code == 409
    assert client.post(left, json=original).status_code == 201
    before = client.get(left).json()
    conflicts = [
        {**original, "note": "Different evidence."},
        {**original, "state": "cleared"},
        {**original, "expected_version": 1},
        decision("cleared", 0), decision("escalated", 1), decision("open", 5),
    ]
    for payload in conflicts:
        assert client.post(left, json=payload).status_code == 409
    assert client.post(left, json={**original, "reviewer": "Second.Analyst"}).status_code == 403
    assert client.get(left).json() == before
    assert client.post(right, json=original).status_code == 201
    assert client.get(right).json()["events"][0]["assessment"]["invoice_number"] == "B"


@pytest.mark.parametrize("patch", [
    {"reviewer": "   "}, {"reviewer": "x" * 81}, {"note": " \n "}, {"note": "x" * 1001},
    {"state": "paid"}, {"expected_version": -1}, {"request_id": "wrong-id"},
])
def test_invalid_decisions_do_not_create_history(client, patch):
    url = review_url(create_invoice(client)["id"])
    assert client.post(url, json={**decision(), **patch}).status_code == 422
    assert client.get(url).json()["events"] == []


def test_review_endpoints_reject_unknown_invoice_and_invalid_source_or_filter(client):
    url = review_url(123456)
    assert client.get(url).status_code == 404
    assert client.post(url, json=decision()).status_code == 404
    assert client.get(url, params={"source": "example"}).status_code == 422
    assert client.get(QUEUE, params={"review_state": "paid"}).status_code == 422


def test_queue_state_counts_and_baselines_include_prior_reviewed_invoices(client):
    first = create_invoice(client, "H1", 100)
    second = create_invoice(client, "H2", 100)
    third = create_invoice(client, "H3", 100)
    target = create_invoice(client, "HIGH", 1_000_000)
    euros = create_invoice(client, "EUR", 1_000_000, "EUR")
    for invoice, state in [(first, "cleared"), (second, "escalated"), (euros, "cleared")]:
        assert client.post(review_url(invoice["id"]), json=decision(state)).status_code == 201

    open_high = queue(client, review_state="open", currency="USD", priority="high")
    assert open_high["counts"] == {"high": 1, "review": 0, "routine": 1}
    assert open_high["total"] == 1
    item = open_high["items"][0]
    assert item["invoice_id"] == target["id"] and item["history_count"] == 3
    assert (item["review_state"], item["review_version"]) == ("open", 0)
    assert item == client.get(f"{INVOICES}/{target['id']}/risk").json()
    cleared = queue(client, review_state="cleared", currency="USD", priority="all")
    assert cleared["counts"] == {"high": 0, "review": 0, "routine": 1}
    assert [(i["invoice_id"], i["review_version"]) for i in cleared["items"]] == [(first["id"], 1)]
    assert queue(client, priority="all") == queue(client, priority="all", review_state="all")
    assert queue(client, priority="all")["total"] == 5

    assert client.post(review_url(first["id"]), json=decision("open", 1)).status_code == 201
    reopened = queue(client, priority="routine", review_state="open", currency="USD")
    assert [(i["invoice_id"], i["review_version"]) for i in reopened["items"]] == [
        (first["id"], 2), (third["id"], 0),
    ]


def test_demo_has_read_only_history_separate_from_live(client):
    demo = {"source": "demo"}
    rows = queue(client, priority="all", **demo)["items"]
    reviewed = [row for row in rows if row["review_version"] > 0]
    assert {"open", "cleared", "escalated"} <= {row["review_state"] for row in reviewed}
    for row in reviewed:
        url = review_url(row["invoice_id"])
        before = client.get(url, params=demo).json()
        assert before["state"] == row["review_state"]
        assert before["version"] == len(before["events"]) == row["review_version"]
        assert before["events"][0]["version"] == before["version"]
        assert client.post(url, params=demo, json=decision("open", before["version"])).status_code == 403
        assert client.get(url, params=demo).json() == before
        assert client.get(url).status_code == 404
    assert client.get(review_url(999999), params=demo).status_code == 404
    assert client.get(INVOICES).json() == []


@pytest.fixture
def migrated_store(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{(tmp_path / 'review.db').as_posix()}")
    monkeypatch.setattr(database, "engine", engine)

    def session():
        with Session(engine) as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, database.get_db, session)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    try:
        command.upgrade(config, "0002")
        with engine.begin() as connection:
            connection.exec_driver_sql("""
                INSERT INTO invoices
                (id, invoice_number, vendor_name, invoice_key, vendor_key, amount_minor, currency, due_date, status)
                VALUES (31, 'INV-31', 'Old Vendor', 'inv-31', 'old vendor', 44, 'EUR', '2027-12-25', 'pending_review')
            """)
        command.upgrade(config, "head")
        yield 31
    finally:
        engine.dispose()


@pytest.mark.parametrize("retry", [False, True], ids=["competing-decisions", "identical-retries"])
def test_two_connections_cannot_duplicate_or_overwrite_a_decision(migrated_store, retry, workspace_client):
    invoice_id = migrated_store
    url = review_url(invoice_id)
    start = Barrier(2)
    original = decision()

    def submit(payload):
        with workspace_client() as client:
            start.wait(timeout=10)
            return client.post(url, json=payload)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(submit, [original, original if retry else decision("escalated")]))
    assert sorted(r.status_code for r in results) == ([200, 201] if retry else [201, 409])
    event = next(r.json() for r in results if r.status_code == 201)
    if retry:
        assert results[0].json() == results[1].json()
    with workspace_client() as fresh_client:
        history = fresh_client.get(url).json()
        assert history["version"] == 1 and history["events"] == [event]
        assert fresh_client.get(f"{INVOICES}/{invoice_id}").json() == {
            "id": 31, "invoice_number": "INV-31", "vendor_name": "Old Vendor", "amount_minor": 44,
            "currency": "EUR", "due_date": "2027-12-25", "status": "pending_review",
        }
