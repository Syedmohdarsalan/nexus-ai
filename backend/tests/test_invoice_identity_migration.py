from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app import database
from app.main import app


def test_upgrade_preserves_legacy_collisions_and_reuses_lowest_id(tmp_path, monkeypatch, workspace_client):
    engine = create_engine(f"sqlite:///{(tmp_path / 'legacy.db').as_posix()}")
    monkeypatch.setattr(database, "engine", engine)

    def session():
        with Session(engine) as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, database.get_db, session)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    try:
        command.upgrade(config, "0001")
        with engine.begin() as connection:
            connection.exec_driver_sql("""
                INSERT INTO invoices (id, invoice_number, vendor_name, amount_minor, currency, due_date, status)
                VALUES (?, ?, ?, ?, 'EUR', '2026-12-25', 'pending_review')
            """, [(20, " inv-1 ", " STRASSE ", 20), (5, "INV-1", "Straße", 5)])

        command.upgrade(config, "head")
        with engine.connect() as connection:
            saved = connection.exec_driver_sql(
                "SELECT id, invoice_number, vendor_name, amount_minor FROM invoices ORDER BY id"
            ).all()
            assert saved == [(5, "INV-1", "Straße", 5), (20, " inv-1 ", " STRASSE ", 20)]
        with workspace_client() as client:
            before = client.get("/api/v1/invoices").json()
            assert [invoice["id"] for invoice in before] == [5, 20]
            csv = "invoice_number,vendor_name,amount_minor,currency,due_date\nInv-1,Strasse,99,USD,2028-01-01\n"
            response = client.post("/api/v1/invoices/import", files={"file": ("old.csv", csv, "text/csv")})
            assert response.status_code == 200
            report = response.json()
            assert (report["imported_count"], report["skipped_count"], report["rejected_count"]) == (0, 1, 0)
            assert report["skipped_invoices"][0]["id"] == 5
            duplicate = client.post("/api/v1/invoices", json={
                "invoice_number": "Inv-1", "vendor_name": "strasse", "amount_minor": 99,
                "currency": "USD", "due_date": "2028-01-01",
            })
            assert duplicate.status_code == 409
            assert client.get("/api/v1/invoices").json() == before
    finally:
        engine.dispose()
