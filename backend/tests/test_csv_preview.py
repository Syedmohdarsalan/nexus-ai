from pathlib import Path

import pytest


INVOICES = "/api/v1/invoices"
PREVIEW = f"{INVOICES}/import/preview"
HEADER = "invoice_number,vendor_name,amount_minor,currency,due_date\n"
SAMPLE = Path(__file__).resolve().parents[2] / "data" / "fraud_test_invoices.csv"


def upload(client, content, filename="invoices.csv"):
    return client.post(PREVIEW, files={"file": (filename, content, "text/csv")})


def test_sample_can_be_previewed_repeatedly_without_changing_saved_invoices(client):
    saved = client.post(INVOICES, json={
        "invoice_number": "INV-101", "vendor_name": "TCS", "amount_minor": 5000000,
        "currency": "INR", "due_date": "2026-12-25",
    })
    assert saved.status_code == 201
    sample = SAMPLE.read_bytes()
    response = upload(client, sample, SAMPLE.name)
    assert response.status_code == 200
    preview = response.json()

    assert preview["filename"] == SAMPLE.name
    assert (preview["total_invoices"], preview["valid_count"], preview["rejected_count"]) == (8, 5, 3)
    assert [invoice["invoice_number"] for invoice in preview["valid_invoices"]] == [
        "INV-101", "INV-102", "INV-103", "INV-104", "INV-105",
    ]
    rejected = preview["rejected_invoices"]
    assert [(record["row"], record["invoice_number"]) for record in rejected] == [
        (7, "INV-101"), (8, "INV-106"), (9, "INV-107"),
    ]
    assert all(record["reason"].strip() for record in rejected)
    assert [record["issues"][0]["field"] for record in rejected] == [
        "invoice_number", "amount_minor", "currency",
    ]
    assert rejected[0]["issues"][0]["code"] == "duplicate_in_file"
    assert upload(client, sample, SAMPLE.name).json() == preview
    assert client.get(INVOICES).json() == [saved.json()]


def test_excel_bom_reordered_columns_and_quoted_fields(client):
    content = (
        "due_date,currency,vendor_name,invoice_number,amount_minor\r\n"
        '2028-02-29, usd ," ACME, Inc. ", INV-01 ,1000000000000\r\n'
    ).encode("utf-8-sig")
    response = upload(client, content, "INVOICES.CSV")
    assert response.status_code == 200
    assert response.json()["valid_invoices"] == [{
        "invoice_number": "INV-01", "vendor_name": "ACME, Inc.",
        "amount_minor": 10**12, "currency": "USD", "due_date": "2028-02-29",
    }]


def test_duplicate_points_to_first_valid_record_by_physical_line(client):
    content = HEADER + (
        'INV-A,"ACME\nLogistics",-4,USD,2026-12-25\n'
        "\n"
        'INV-A,"ACME\nLogistics",20,USD,2026-12-25\n'
        ' inv-a ," acme\nlogistics ",22,USD,2026-12-25\n'
        "INV-A,Other Vendor,20,EUR,2026-12-25\n"
    )
    preview = upload(client, content).json()
    assert preview["total_invoices"] == 4
    assert [invoice["vendor_name"] for invoice in preview["valid_invoices"]] == [
        "ACME\nLogistics", "Other Vendor",
    ]
    rejected = preview["rejected_invoices"]
    assert [record["row"] for record in rejected] == [2, 7]
    duplicate = rejected[1]
    assert [(issue["field"], issue["code"]) for issue in duplicate["issues"]] == [
        ("invoice_number", "duplicate_in_file"),
    ]
    assert "5" in duplicate["reason"]


def test_rows_with_invalid_fields_do_not_block_later_rows(client):
    content = HEADER + (
        "INV-1,Vendor,10.50,INR,2026-12-25\n"
        "INV-2,Vendor,1000000000001,INR,2026-12-25\n"
        "INV-3,Vendor,100,INR,2026-02-29\n"
        "INV-4,Vendor,100,USD\n"
        "INV-5,Vendor,100,USD,2026-12-25,unexpected\n"
        "INV-6, ,100,ABC,2026-12-25\n"
        "INV-7,Vendor,100,USD,2026-12-25\n"
    )
    response = upload(client, content)
    assert response.status_code == 200
    preview = response.json()
    assert (preview["total_invoices"], preview["valid_count"], preview["rejected_count"]) == (7, 1, 6)
    assert preview["valid_invoices"][0]["invoice_number"] == "INV-7"
    assert [record["row"] for record in preview["rejected_invoices"]] == [2, 3, 4, 5, 6, 7]
    assert {issue["field"] for issue in preview["rejected_invoices"][-1]["issues"]} == {
        "vendor_name", "currency",
    }
    assert all(record["reason"].strip() for record in preview["rejected_invoices"])
    assert {issue["field"] for issue in preview["rejected_invoices"][-1]["issues"]} == {
        "vendor_name", "currency",
    }


@pytest.mark.parametrize("content", [
    b"",
    b"invoice_number,vendor_name,amount_minor,currency\n",
    b"invoice_number,vendor_name,amount_minor,currency,currency,due_date\n",
    b"invoice_number,vendor_name,amount_minor,currency,due_date,extra\n",
    HEADER.encode() + b"INV-1,\xff,12,USD,2026-12-25\n",
    HEADER + 'INV-1,"unterminated,12,USD,2026-12-25\n',
], ids=["empty", "missing-header", "duplicate-header", "extra-header", "invalid-utf8", "broken-quotes"])
def test_invalid_file_fails_as_a_whole(client, content):
    response = upload(client, content)
    assert response.status_code == 400
    assert response.json()["detail"]


def test_header_only_preview_contains_no_invoices(client):
    response = upload(client, HEADER + "\n\n")
    assert response.status_code == 200
    preview = response.json()
    assert (preview["total_invoices"], preview["valid_count"], preview["rejected_count"]) == (0, 0, 0)
    assert preview["valid_invoices"] == preview["rejected_invoices"] == []


def test_upload_requires_a_csv_file(client):
    assert client.post(PREVIEW).status_code == 422
    assert upload(client, HEADER, "invoices.xlsx").status_code == 400


def test_file_over_size_limit(client):
    assert upload(client, b"x" * (1024 * 1024 + 1)).status_code == 413


def test_long_vendor_field_only_rejects_its_own_row(client):
    content = HEADER + f"INV-1,{'V' * 150_000},10,USD,2026-12-25\nINV-2,Vendor,10,USD,2026-12-25\n"
    response = upload(client, content)
    assert response.status_code == 200
    preview = response.json()
    assert [invoice["invoice_number"] for invoice in preview["valid_invoices"]] == ["INV-2"]
    assert preview["rejected_invoices"][0]["issues"][0]["field"] == "vendor_name"


def test_invoice_count_limit_is_inclusive(client):
    records = "".join(f"{index},Vendor,1,USD,2026-12-25\n" for index in range(5000))
    response = upload(client, HEADER + records)
    assert response.status_code == 200
    assert response.json()["valid_count"] == 5000
    response = upload(client, HEADER + records + "last,Vendor,1,USD,2026-12-25\n")
    assert response.status_code == 400
