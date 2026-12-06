from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.database import Base, get_db
from app.main import app


INVOICES = "/api/v1/invoices"
IMPORT = f"{INVOICES}/import"
HEADER = "invoice_number,vendor_name,amount_minor,currency,due_date\n"
SAMPLE = Path(__file__).resolve().parents[2] / "data" / "fraud_test_invoices.csv"


def upload(client, content, filename="invoices.csv"):
    return client.post(IMPORT, files={"file": (filename, content, "text/csv")})


def outcome(report):
    return (report["imported_count"], report["skipped_count"], report["rejected_count"])


def test_sample_import_then_retry_keeps_original_ids(client):
    content = SAMPLE.read_bytes()
    response = upload(client, content, SAMPLE.name)
    assert response.status_code == 200
    first = response.json()
    assert first["filename"] == SAMPLE.name
    assert first["total_invoices"] == 8
    assert outcome(first) == (5, 0, 3)
    assert first["skipped_invoices"] == []
    assert [record["row"] for record in first["imported_invoices"]] == [2, 3, 4, 5, 6]

    saved = client.get(INVOICES).json()
    assert len(saved) == 5
    assert {invoice["status"] for invoice in saved} == {"pending_review"}
    for record, invoice in zip(first["imported_invoices"], saved, strict=True):
        assert record["invoice_number"] == invoice["invoice_number"]
        assert record["vendor_name"] == invoice["vendor_name"]
        assert record["id"] == invoice["id"]
    preview = client.post(f"{IMPORT}/preview", files={"file": (SAMPLE.name, content, "text/csv")}).json()
    assert first["rejected_invoices"] == preview["rejected_invoices"]

    response = upload(client, content, SAMPLE.name)
    assert response.status_code == 200
    retry = response.json()
    assert outcome(retry) == (0, 5, 3)
    assert retry["imported_invoices"] == []
    assert [(row["row"], row["id"]) for row in retry["skipped_invoices"]] == [
        (row["row"], row["id"]) for row in first["imported_invoices"]
    ]
    assert retry["rejected_invoices"] == first["rejected_invoices"]
    assert client.get(INVOICES).json() == saved


def test_mixed_import_matches_manual_invoices_by_normalized_identity(client):
    saved = client.post(INVOICES, json={
        "invoice_number": "INV-1", "vendor_name": "Straße", "amount_minor": 50,
        "currency": "EUR", "due_date": "2026-12-25",
    })
    assert saved.status_code == 201
    original = saved.json()
    content = HEADER + (
        "\n"
        " inv-1 , STRASSE ,9999,USD,2028-01-01\n"
        'INV-1,"Other\nVendor",100,USD,2026-12-25\n'
        "INV-2,Main,0,INR,2026-12-25\n"
        "INV-3,Main,80,INR,2026-12-25\n"
    )
    response = upload(client, content)
    assert response.status_code == 200
    report = response.json()
    assert report["total_invoices"] == 4
    assert outcome(report) == (2, 1, 1)
    assert [(row["row"], row["id"]) for row in report["skipped_invoices"]] == [(3, original["id"])]
    assert [(row["row"], row["invoice_number"]) for row in report["imported_invoices"]] == [
        (4, "INV-1"), (7, "INV-3"),
    ]
    assert [row["row"] for row in report["rejected_invoices"]] == [6]
    assert client.get(f"{INVOICES}/{original['id']}").json() == original

    duplicate = client.post(INVOICES, json={
        "invoice_number": " inv-3 ", "vendor_name": " MAIN ", "amount_minor": 500,
        "currency": "EUR", "due_date": "2028-01-01",
    })
    assert duplicate.status_code == 409
    assert len(client.get(INVOICES).json()) == 3


def test_file_with_broken_trailing_record_saves_nothing(client):
    response = upload(client, HEADER + 'INV-1,Main,1,INR,2026-12-25\nINV-2,"unfinished\n')
    assert response.status_code == 400
    assert client.get(INVOICES).json() == []


def test_header_only_returns_an_empty_import_report(client):
    response = upload(client, HEADER)
    assert response.status_code == 200
    report = response.json()
    assert report["total_invoices"] == 0
    assert outcome(report) == (0, 0, 0)
    assert report["imported_invoices"] == report["skipped_invoices"] == report["rejected_invoices"] == []


@pytest.fixture
def file_db(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{(tmp_path / 'nexus.db').as_posix()}")
    Base.metadata.create_all(engine)

    def session():
        with Session(engine) as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, session)
    try:
        yield engine
    finally:
        engine.dispose()


def test_concurrent_overlapping_imports_store_shared_invoice_once(file_db, workspace_client):
    start = Barrier(2)

    def import_batch(suffix):
        with workspace_client() as client:
            start.wait(timeout=10)
            response = upload(client, HEADER + (
                "SHARED,Main,12,USD,2026-12-25\n"
                f"INV-{suffix},Main,50,INR,2026-12-25\n"
            ))
            assert response.status_code == 200
            return response.json()

    with ThreadPoolExecutor(max_workers=2) as workers:
        reports = list(workers.map(import_batch, ["A", "B"]))

    assert sorted(outcome(report) for report in reports) == [(1, 1, 0), (2, 0, 0)]
    shared = [
        row for report in reports for row in report["imported_invoices"] + report["skipped_invoices"]
        if row["invoice_number"] == "SHARED"
    ]
    assert len(shared) == 2
    assert shared[0]["id"] == shared[1]["id"]
    with workspace_client() as client:
        assert sorted(row["invoice_number"] for row in client.get(INVOICES).json()) == ["INV-A", "INV-B", "SHARED"]


def test_storage_failure_rolls_back_whole_batch(file_db, workspace_client):
    with file_db.begin() as connection:
        connection.exec_driver_sql("""
            CREATE TRIGGER fail_late_invoice BEFORE INSERT ON invoices
            WHEN NEW.invoice_number = 'INV-125'
            BEGIN SELECT RAISE(ABORT, 'simulated write failure'); END
        """)
    records = "".join(f"INV-{i},Main,1,INR,2026-12-25\n" for i in range(1, 126))
    with workspace_client(raise_server_exceptions=False) as client:
        response = upload(client, HEADER + records)
        assert response.status_code >= 500
        assert client.get(INVOICES).json() == []
