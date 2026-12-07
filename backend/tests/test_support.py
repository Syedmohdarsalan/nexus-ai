from contextlib import ExitStack
from pathlib import Path
from secrets import token_urlsafe
from uuid import uuid4

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from app import database
from app.main import app


AUTH = "/api/v1/auth"
TICKETS = "/api/v1/support/tickets"


def identity(name):
    return {"username": name, "password": token_urlsafe(24)}


def browser(stack):
    c = stack.enter_context(TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 32101)))
    c.headers["X-Nexus-Request"] = "1"
    return c


def test_public_signup_stays_customer_and_does_not_claim_first_admin(anonymous_client):
    new = identity("Customer-1")
    assert anonymous_client.post(AUTH + "/signup", json=new).status_code == 403
    anonymous_client.headers["X-Nexus-Request"] = "1"
    assert anonymous_client.post(AUTH + "/signup", json={**new, "role": "admin"}).status_code == 422
    response = anonymous_client.post(AUTH + "/signup", json=new)
    assert response.status_code == 201 and response.json()["user"]["role"] == "customer"
    for path in ("/api/v1/invoices", "/api/v1/review-queue", "/api/v1/invoices/1/risk",
                 "/api/v1/invoices/1/payment-scenario", AUTH + "/users"):
        assert anonymous_client.get(path).status_code == 403
    assert anonymous_client.get("/api/v1/invoices/1/risk?source=demo").status_code == 200
    assert anonymous_client.post("/api/v1/invoices/import/preview", files={"file": ("a.csv", b"a")}).status_code == 403
    assert anonymous_client.post(AUTH + "/logout").status_code == 204
    assert anonymous_client.get(AUTH + "/session").json()["setup_required"] is True
    assert anonymous_client.post(AUTH + "/setup", json=new).status_code == 409
    admin = anonymous_client.post(AUTH + "/setup", json=identity("Team-Admin"))
    assert admin.status_code == 201 and admin.json()["user"]["role"] == "admin"
    assert anonymous_client.patch(AUTH + "/users/" + str(response.json()["user"]["id"]), json={"role": "admin"}).status_code == 409
    assert anonymous_client.post(AUTH + "/setup", json=identity("Else")).status_code == 409
    anonymous_client.post(AUTH + "/logout")
    assert anonymous_client.post(AUTH + "/login", json=new).json()["user"]["role"] == "customer"


def test_ticket_privacy_conversation_and_retry(client):
    with ExitStack() as stack:
        customer, stranger, staff, viewer = [browser(stack) for _ in range(4)]
        for c, name in ((customer, "Customer-A"), (stranger, "Customer-B")):
            assert c.post(AUTH + "/signup", json=identity(name)).status_code == 201
        for c, role in ((staff, "reviewer"), (viewer, "viewer")):
            credentials = identity(role)
            assert client.post(AUTH + "/users", json={**credentials, "role": role}).status_code == 201
            assert c.post(AUTH + "/login", json=credentials).status_code == 200

        payload = {"subject": "Import question", "message": "Can I use USD?", "request_id": str(uuid4())}
        opened = customer.post(TICKETS, json=payload)
        assert opened.status_code == 201
        ticket = opened.json()
        url = TICKETS + "/" + str(ticket["id"])
        assert ticket["messages"][0]["author"] == "Customer-A" and ticket["status"] == "open"
        assert customer.post(TICKETS, json=payload).json()["id"] == ticket["id"]
        assert customer.post(TICKETS, json={**payload, "subject": "Different"}).status_code == 409
        assert stranger.get(TICKETS).json()["total"] == 0
        assert stranger.get(url).status_code == 404
        assert stranger.post(url + "/replies", json={"message": "Hello"}).status_code == 404
        assert stranger.patch(url, json={"status": "closed"}).status_code == 404
        for path in (TICKETS, url):
            assert viewer.get(path).status_code == 403
        assert viewer.post(url + "/replies", json={"message": "Hi"}).status_code == 403
        assert client.post(TICKETS, json=payload).status_code == 403
        assert staff.get(TICKETS).json()["items"][0]["customer"] == "Customer-A"
        assert customer.patch(url, json={"status": "closed"}).status_code == 403
        answer = {"message": "USD is supported.", "request_id": str(uuid4())}
        reply = staff.post(url + "/replies", json=answer)
        assert reply.status_code == 201 and reply.json()["messages"][1]["author_role"] == "reviewer"
        assert staff.post(url + "/replies", json=answer).status_code == 200
        assert len(customer.get(url).json()["messages"]) == 2
        assert customer.post(url + "/replies", json={"message": "Thanks!"}).status_code == 201
        assert client.patch(url, json={"status": "closed"}).status_code == 200
        assert customer.post(url + "/replies", json={"message": "Another detail"}).status_code == 409
        assert customer.get(TICKETS, params={"status": "closed"}).json()["total"] == 1
        assert staff.patch(url, json={"status": "open"}).json()["status"] == "open"


def test_ticket_input_validation_and_private_responses(anonymous_client):
    assert anonymous_client.get(TICKETS).status_code == 401
    assert anonymous_client.get(TICKETS + "/1").status_code == 401
    anonymous_client.headers["X-Nexus-Request"] = "1"
    assert anonymous_client.post(AUTH + "/signup", json=identity("Support-Customer")).status_code == 201
    for payload in ({"subject": "", "message": "Test"}, {"subject": "Hi", "message": "  "},
                    {"subject": "Hi", "message": "Test", "customer_id": 1000}):
        assert anonymous_client.post(TICKETS, json=payload).status_code == 422
    result = anonymous_client.get(TICKETS)
    assert result.headers["cache-control"] == "no-store" and result.json()["total"] == 0


def test_support_migration_preserves_existing_team_account_and_session(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{(tmp_path / 'old-team.db').as_posix()}")
    monkeypatch.setattr(database, "engine", engine)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    try:
        command.upgrade(config, "0004")
        with engine.begin() as db:
            db.exec_driver_sql("""
                INSERT INTO user_accounts(id, username, username_key, password_hash, role, enabled)
                VALUES (17, 'Old-Team', 'old-team', 'stored-hash', 'reviewer', 1)
            """)
            db.exec_driver_sql("INSERT INTO user_sessions VALUES ('token-digest', 17, 2000000000)")
        command.upgrade(config, "head")
        with engine.begin() as db:
            assert db.exec_driver_sql("""
                SELECT a.id, a.role, a.password_hash, s.token_hash FROM user_accounts a
                JOIN user_sessions s ON s.user_id=a.id
            """).one() == (17, "reviewer", "stored-hash", "token-digest")
            assert not db.exec_driver_sql("PRAGMA foreign_key_check").all()
            assert db.exec_driver_sql("SELECT COUNT(*) FROM support_tickets").scalar_one() == 0
    finally:
        engine.dispose()
