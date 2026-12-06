from contextlib import closing
from pathlib import Path
import sqlite3
from secrets import token_urlsafe
from uuid import uuid4

from fastapi.testclient import TestClient

from app.main import app
from app.private_store import private_database


def test_private_finance_permissions_and_signed_attribution(client):
    created = client.post("/api/v1/invoices", json={"invoice_number": "LOCAL-ONLY", "vendor_name": "Private supplier",
                          "amount_minor": 100, "currency": "EUR", "due_date": "2027-01-01"})
    invoice_id = created.json()["id"]
    base = f"/api/v1/invoices/{invoice_id}"
    viewer = {"username": "Audit.Reader", "password": token_urlsafe(24), "role": "viewer"}
    reviewer = {"username": "Finance.Reviewer", "password": token_urlsafe(24), "role": "reviewer"}
    for account in (viewer, reviewer):
        assert client.post("/api/v1/auth/users", json=account).status_code == 201
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 31003),
                    headers={"X-Nexus-Request": "1"}) as staff:
        for path in ("/api/v1/invoices", base, base + "/reviews", base + "/risk", "/api/v1/review-queue"):
            assert staff.get(path).status_code == 401
        public = staff.get(base + "/risk?source=demo")
        assert public.status_code == 200 and public.json()["invoice_number"] != "LOCAL-ONLY"
        assert staff.post("/api/v1/auth/login", json={k: viewer[k] for k in ("username", "password")}).status_code == 200
        decision = {"state": "escalated", "note": "Check delivery date.", "expected_version": 0, "request_id": str(uuid4())}
        assert staff.get(base).status_code == 200 and staff.get(base + "/reviews").status_code == 200
        assert staff.post(base + "/reviews", json=decision).status_code == 403
        assert staff.post("/api/v1/invoices/import", files={"file": ("invoices.csv", "", "text/csv")}).status_code == 403
        assert staff.get("/api/v1/auth/users").status_code == 403
        assert staff.post("/api/v1/auth/logout").status_code == 204
        login = staff.post("/api/v1/auth/login", json={k: reviewer[k] for k in ("username", "password")})
        assert login.status_code == 200
        assert staff.post(base + "/reviews", json={**decision, "reviewer": "Isha.Khan"}).status_code == 403
        saved = staff.post(base + "/reviews", json=decision)
        assert saved.status_code == 201 and saved.json()["reviewer"] == reviewer["username"]
        assert saved.json()["reviewer_user_id"] == login.json()["user"]["id"]
        assert client.patch(f"/api/v1/auth/users/{login.json()['user']['id']}", json={"enabled": False}).status_code == 200
        assert staff.get(base + "/reviews").status_code == 401


def test_response_privacy_and_browser_entry_points(anonymous_client):
    c = anonymous_client
    assert c.get("/", headers={"Accept": "text/html"}, follow_redirects=False).headers["location"] == "/review"
    for url in ("/review", "/intake", "/account", "/api/v1/auth/session"):
        r = c.get(url)
        assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
        assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    docs = c.get("/docs")
    assert "/docs-assets/vendor/swagger-ui-bundle.js" in docs.text
    assert not any(cdn in docs.text for cdn in ("unpkg.com", "jsdelivr.net"))
    secret = "sensitive-value"
    r = c.post("/api/v1/auth/login", json={"username": "!", "password": secret}, headers={"X-Nexus-Request": "1"})
    assert r.status_code == 422 and secret not in r.text
    public_bytes = c.get("/intake/sample.csv").content
    assert public_bytes == (Path(__file__).resolve().parents[2] / "data" / "fraud_test_invoices.csv").read_bytes()
    with TestClient(app, base_url="http://workspace.example", client=("192.0.2.5", 45000)) as remote:
        assert remote.get("/api/v1/auth/session").status_code == 403


def test_private_database_copies_existing_records_exactly_once(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "local"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    legacy = tmp_path / "legacy.db"
    with closing(sqlite3.connect(legacy)) as db:
        db.execute("CREATE TABLE invoice_marker (id INTEGER PRIMARY KEY)")
        db.execute("INSERT INTO invoice_marker VALUES (1)")
        db.commit()
    target = private_database(legacy)
    assert target != legacy and target.is_relative_to(tmp_path)
    with closing(sqlite3.connect(target)) as db:
        assert db.execute("SELECT id FROM invoice_marker").fetchall() == [(1,)]
        db.execute("INSERT INTO invoice_marker VALUES (2)")
        db.commit()
    assert private_database(legacy) == target
    with closing(sqlite3.connect(target)) as db:
        assert db.execute("SELECT COUNT(*) FROM invoice_marker").fetchone() == (2,)
