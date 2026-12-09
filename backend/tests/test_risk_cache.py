from datetime import date, timedelta

from app import risk_cache


def add(client, number, amount, vendor="Cache Vendor"):
    payload = {"invoice_number": number, "vendor_name": vendor, "amount_minor": amount, "currency": "USD",
               "due_date": (date(2027, 1, 1) + timedelta(days=len(number))).isoformat()}
    response = client.post("/api/v1/invoices", json=payload)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def queue(client, **params):
    response = client.get("/api/v1/review-queue", params={"priority": "all", "limit": 100, **params})
    assert response.status_code == 200, response.text
    return response.json()


def test_queue_assesses_new_invoices_after_cached_ones(client):
    for index, amount in enumerate((100_00, 110_00, 105_00), 1):
        add(client, f"C-{index}", amount)
    assert queue(client)["counts"] == {"high": 0, "review": 0, "routine": 3}
    spike = add(client, "C-4", 400_00)
    result = queue(client, priority="flagged")
    assert [item["invoice_id"] for item in result["items"]] == [spike]
    assert result["items"][0]["flags"][0]["code"] == "vendor_spike"


def test_queue_rebuilds_when_stored_invoices_change(client):
    first = add(client, "R-1", 100_00)
    add(client, "R-2", 100_00)
    assert queue(client)["total"] == 2
    for snapshot in list(risk_cache._snapshots.values()):
        snapshot.count += 1  # Simulate rows removed outside the API.
    assert queue(client)["total"] == 2
    assert queue(client)["items"][0]["invoice_id"] in {first, first + 1}


def test_queue_reflects_decisions_without_reassessing(client):
    invoice_id = add(client, "D-1", 2_000_000)
    decision = {"state": "escalated", "note": "Checking the order.", "expected_version": 0,
                "request_id": "6f0d4a3e-9d1b-4c43-a3f8-6b1b2b3c4d5e"}
    assert client.post(f"/api/v1/invoices/{invoice_id}/reviews", json=decision).status_code == 201
    item = queue(client, review_state="escalated")["items"][0]
    assert (item["invoice_id"], item["review_state"], item["review_version"]) == (invoice_id, "escalated", 1)
    assert queue(client, review_state="open")["total"] == 0
