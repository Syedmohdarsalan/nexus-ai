from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
import sqlite3
from threading import Barrier

import pytest

from app import demo_store
from app.review_demo import DEMO_COUNT, demo_invoices
from app.risk_history import VendorHistory


def fingerprint():
    digest = sha256()
    with closing(sqlite3.connect(demo_store.demo_path())) as db:
        for assessment, events in db.execute("SELECT assessment, events FROM demo_invoices ORDER BY id"):
            digest.update(assessment.encode())
            digest.update(events.encode())
    return digest.digest()


def test_concurrent_first_use_builds_one_complete_reproducible_database(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_DEMO_DIR", str(tmp_path))
    start = Barrier(4)

    def first_page(_):
        start.wait(timeout=10)
        return demo_store.demo_queue("all", limit=5)

    with ThreadPoolExecutor(max_workers=4) as workers:
        pages = list(workers.map(first_page, range(4)))
    assert all(page == pages[0] for page in pages)
    assert pages[0]["total"] == sum(pages[0]["counts"].values()) == DEMO_COUNT == 12_000
    digest = fingerprint()
    with closing(demo_store._connect(rebuild=True)) as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert fingerprint() == digest


def test_demo_snapshots_and_filtered_pages_match_full_intake_history(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_DEMO_DIR", str(tmp_path))
    history = VendorHistory()
    expected = []
    vendors = set()
    for invoice in demo_invoices():
        risk = history.assess_next(invoice)
        vendors.add(invoice.vendor_name)
        if invoice.id in (1, 10, 12, 13, 15, 12000):
            detail = demo_store.demo_detail(invoice.id)
            assert {k: detail[k] for k in type(risk).model_fields} == risk.model_dump(mode="json")
        if risk.currency == "INR" and risk.priority == "routine":
            expected.append((risk.due_date, risk.invoice_id))
    assert len(vendors) >= 200
    assert demo_store.demo_detail(1)["invoice_number"] == "NOR-2301"
    assert demo_store.demo_detail(15)["invoice_number"] == "NOR-2305"
    assert demo_store.demo_history(10)["state"] == "escalated"
    assert demo_store.demo_history(12)["state"] == "cleared"
    assert demo_store.demo_history(13)["version"] == 2
    assert demo_store.demo_history(12001) is None
    expected.sort()
    page = demo_store.demo_queue("routine", "INR", "all", limit=9, offset=250)
    assert page["counts"]["routine"] == page["total"] == len(expected)
    assert [row["invoice_id"] for row in page["items"]] == [invoice_id for _, invoice_id in expected[250:259]]
    assert demo_store.demo_queue("all", offset=12000)["items"] == []
    reviewed = demo_store.demo_queue("all", "USD", "cleared", limit=10)
    assert reviewed["total"] == sum(reviewed["counts"].values()) > 10
    for result in reviewed["items"]:
        assert result["review_state"] == "cleared" and result["currency"] == "USD"
        timeline = demo_store.demo_history(result["invoice_id"])
        assert timeline["version"] == len(timeline["events"]) == result["review_version"]
        assert timeline["events"][0]["assessment"]["flags"] == result["flags"]


def test_rebuild_refuses_an_unrelated_database(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_DEMO_DIR", str(tmp_path))
    with closing(sqlite3.connect(demo_store.demo_path())) as db:
        db.execute("CREATE TABLE private_records(id INTEGER)")
        db.execute("INSERT INTO private_records VALUES (91)")
        db.commit()
    with pytest.raises(ValueError, match="different database"):
        demo_store._connect(rebuild=True)
    with closing(sqlite3.connect(demo_store.demo_path())) as db:
        assert db.execute("SELECT * FROM private_records").fetchall() == [(91,)]
