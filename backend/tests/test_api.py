import pytest

PAYLOAD = {"invoice_number": "INV-001", "vendor_name": "Demo Cloud Services", "amount_minor": 2500000, "currency": "INR", "due_date": "2026-12-15"}

def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}

def test_create_and_retrieve_invoice(client):
    response = client.post("/api/v1/invoices", json=PAYLOAD)
    assert response.status_code == 201
    invoice = response.json()
    assert invoice["status"] == "pending_review"
    assert invoice["amount_minor"] == 2500000
    assert client.get(f"/api/v1/invoices/{invoice['id']}").json() == invoice
    assert client.get("/api/v1/invoices").json() == [invoice]

def test_duplicate_invoice(client):
    assert client.post("/api/v1/invoices", json=PAYLOAD).status_code == 201
    assert client.post("/api/v1/invoices", json=PAYLOAD).status_code == 409

def test_same_number_different_vendor(client):
    assert client.post("/api/v1/invoices", json=PAYLOAD).status_code == 201
    assert client.post("/api/v1/invoices", json={**PAYLOAD, "vendor_name": "Other Demo Vendor"}).status_code == 201

@pytest.mark.parametrize("patch", [{"amount_minor": 0}, {"amount_minor": -1}, {"amount_minor": 10.5}, {"currency": "XYZ"}, {"due_date": "invalid"}, {"status": "paid"}])
def test_invalid_invoice(client, patch):
    assert client.post("/api/v1/invoices", json={**PAYLOAD, **patch}).status_code == 422

def test_missing_invoice(client):
    assert client.get("/api/v1/invoices/999").status_code == 404

def test_empty_list(client):
    assert client.get("/api/v1/invoices").json() == []
