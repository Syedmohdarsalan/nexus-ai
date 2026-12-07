from secrets import token_urlsafe

import pytest

from app import assistant_local
from app.assistant_evidence import Fact

ASK = "/api/v1/assistant/ask"


@pytest.fixture(autouse=True)
def no_runtime(monkeypatch):
    # The API suite is independent of whether an optional local model is installed.
    monkeypatch.setattr(assistant_local, "available", lambda: False)


def ask(client, **payload):
    return client.post(ASK, json={"question": "Why was this invoice flagged?", **payload},
                       headers={"X-Nexus-Request": "1"})


def test_public_sources_and_fallback(anonymous_client):
    assert anonymous_client.get("/api/v1/assistant/status").json()["available"] is False
    result = ask(anonymous_client, question="How do I import a CSV?").json()
    assert (result["scope"], result["mode"], result["model"]) == ("product", "evidence", None)
    assert "5,000" in result["answer"] and result["sources"][0]["url"] == "/intake"
    demo = ask(anonymous_client, question="Why was NOR-2304 flagged?").json()
    assert demo["scope"] == "demo" and "18,450.00" in demo["answer"] and "2,050.00" in demo["answer"]
    assert demo["sources"][0]["url"] == "/api/v1/invoices/10/risk?source=demo"
    count = ask(anonymous_client, scope="demo").json()
    assert "12,000" in count["answer"]


def test_real_payment_scenario(anonymous_client):
    result = ask(anonymous_client, scope="demo", invoice_id=10, question="Which fee is lowest with a 4-day deadline?").json()
    assert "Demo Economy" in result["answer"] and "95.79" in result["answer"]
    assert result["sources"][0]["url"].endswith("source=demo&max_days=4")
    assert ask(anonymous_client, scope="demo", invoice_id=999999).status_code == 404


def test_authorization_and_validation(anonymous_client):
    assert ask(anonymous_client, scope="workspace").status_code == 401
    assert ask(anonymous_client, scope="support").status_code == 401
    assert anonymous_client.post(ASK, json={"question": "How to import?"}).status_code == 403
    assert ask(anonymous_client, scope="product", invoice_id=1).status_code == 422
    assert ask(anonymous_client, scope="product", ticket_id=1).status_code == 422
    assert ask(anonymous_client, question="x"*601).status_code == 422
    assert ask(anonymous_client, context={"url": "https://example.invalid"}).status_code == 422


def test_live_evidence_is_separate(client):
    response = client.post("/api/v1/invoices", json={"invoice_number":"STAFF-1", "vendor_name":"Private Fixture",
        "amount_minor":1500000, "currency":"USD", "due_date":"2027-01-01"})
    assert response.status_code == 201
    item = response.json()["id"]
    result = ask(client, scope="workspace", invoice_id=item).json()
    assert result["scope"] == "workspace" and "STAFF-1" in result["answer"] and "15,000.00" in result["answer"]
    assert result["sources"][0]["url"] == f"/review?priority=all&invoice_id={item}"
    assert "1 stored invoices" in ask(client, scope="workspace").json()["answer"]
    assert "STAFF-1" not in ask(client, scope="demo", invoice_id=item).json()["answer"]


def test_customer_support_evidence_is_owner_scoped(client):
    passwords = {user: token_urlsafe(20) for user in ("Alice.Customer", "Ben.Customer", "Staff.Viewer")}
    assert client.post("/api/v1/auth/users", json={
        "username": "Staff.Viewer", "password": passwords["Staff.Viewer"], "role": "viewer",
    }).status_code == 201
    for username in ("Alice.Customer", "Ben.Customer"):
        client.post("/api/v1/auth/logout")
        assert client.post("/api/v1/auth/signup", json={"username": username, "password": passwords[username]}).status_code == 201
    def login(username):
        client.post("/api/v1/auth/logout")
        assert client.post("/api/v1/auth/login", json={"username":username,"password":passwords[username]}).status_code == 200
    login("Alice.Customer")
    ticket = client.post("/api/v1/support/tickets", json={"subject":"Private subject","message":"Private customer message"}).json()
    result = ask(client, scope="support",ticket_id=ticket["id"]).json()
    assert "open" in result["answer"] and "Private" not in result["answer"]
    assert "1 open" in ask(client, scope="support").json()["answer"]
    assert ask(client, scope="workspace").status_code == 403
    login("Ben.Customer")
    assert ask(client, scope="support", ticket_id=ticket["id"]).status_code == 404
    assert "0 open" in ask(client, scope="support").json()["answer"]
    login("Staff.Viewer")
    assert ask(client, scope="support").status_code == 403


@pytest.mark.parametrize("model_output,accepted", [('{"ids":[2,1]}', True), ('{"ids":[17]}',False),('invented prose',False),('{"ids":[true]}',False)])
def test_only_cited_evidence_selected(monkeypatch, model_output, accepted):
    monkeypatch.setattr(assistant_local, "available", lambda: True)
    monkeypatch.setattr(assistant_local, "_call", lambda *args,**kwargs: {"choices":[{"message":{"content":model_output}}]})
    facts = [Fact("First fact","Source","/docs"),Fact("Second fact","Source","/docs")]
    selection = assistant_local.select_facts("Question?",facts)
    assert selection == ([facts[1],facts[0]] if accepted else None)
