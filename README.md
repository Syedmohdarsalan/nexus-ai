# NEXUS AI
The Intelligent Financial Operations & Autonomous Payment Platform.

The local FastAPI backend accepts individual invoices, previews CSV uploads and imports validated invoices into SQLite for review. Use synthetic data and keep the unauthenticated development server on localhost.

## Windows setup (PowerShell)
Install Python 3.12 or 3.13, Git and VS Code. Open this folder in VS Code. From the root:

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

The commands use the virtual environment's Python directly so PowerShell script execution policy need not be changed. On macOS/Linux, substitute `.venv/bin/python` for the Windows path.

Open http://127.0.0.1:8000/docs in your browser. Click POST /api/v1/invoices, Try it out, and paste:

```json
{"invoice_number":"INV-001","vendor_name":"Demo Cloud Services","amount_minor":2500000,"currency":"INR","due_date":"2026-12-15"}
```

Expect HTTP 201 with a generated ID and `pending_review` status. `GET /api/v1/invoices` returns the saved record. Repeating the same vendor/invoice pair returns HTTP 409. A negative amount returns HTTP 422.

## Preview a CSV

Open [Swagger UI](http://127.0.0.1:8000/docs), expand `POST /api/v1/invoices/import/preview` and select **Try it out**. Choose [fraud_test_invoices.csv](data/fraud_test_invoices.csv) for `file`, then select **Execute**. To try the same upload from a second PowerShell window in the repository root, run

```powershell
curl.exe -F "file=@data/fraud_test_invoices.csv" http://127.0.0.1:8000/api/v1/invoices/import/preview
```

Use a UTF-8 `.csv` file with the header `invoice_number,vendor_name,amount_minor,currency,due_date`. Each file can contain up to 5,000 invoice records and occupy up to 1 MiB including the header. The preview rejects a row if an earlier valid row in the same file has the same vendor name and invoice number, ignoring letter case and surrounding spaces. It leaves the database untouched.

The sample returns HTTP 200 with `total_invoices` **8**, `valid_count` **5** and `rejected_count` **3**. The physical line numbers include the header on line 1.

| Rejected line | Invoice | Reason |
| --- | --- | --- |
| 7 | INV-101 | Repeats the TCS invoice on line 2 |
| 8 | INV-106 | `amount_minor` is negative |
| 9 | INV-107 | `ABC` is outside the supported currencies (INR, USD, EUR) |

The response also includes `filename`, `valid_invoices` with normalized invoice fields, and `rejected_invoices` with `row`, `invoice_number`, `reason` and a list of `issues`. Each issue includes `field`, `code` and `message`. A header-only CSV returns zero counts. An empty file returns HTTP 400.

## Import a CSV into SQLite

Run `.\.venv\Scripts\python.exe -m alembic upgrade head` from `backend` before starting the server, as shown in the setup above. In Swagger UI, select `POST /api/v1/invoices/import` and upload the same file. From PowerShell in the repository root, use

```powershell
curl.exe -F "file=@data/fraud_test_invoices.csv" http://127.0.0.1:8000/api/v1/invoices/import
```

Import applies the preview's file limits and row validation, then saves each new valid invoice as `pending_review`. It skips a valid row when its vendor name and invoice number match a saved invoice, ignoring letter case and surrounding spaces. Later duplicates within the file still count as rejected rows.

| Sample upload | `imported_count` | `skipped_count` | `rejected_count` |
| --- | ---: | ---: | ---: |
| First upload with no matches in SQLite | 5 | 0 | 3 |
| Repeat upload | 0 | 5 | 3 |

The response includes `filename`, `total_invoices` and the three counts above. Entries in `imported_invoices` and `skipped_invoices` identify the source `row`, database `id`, `invoice_number` and `vendor_name`. `rejected_invoices` uses the same row and issue details as preview. Use `GET /api/v1/invoices` to list the saved invoices.

## Layout
- backend/app: application entry point, database, models, validation, invoice endpoints
- backend/alembic: versioned database migration
- backend/tests: automated API tests
- frontend: placeholder for future React UI
- data: synthetic CSVs for previewing valid and rejected invoices
- docs: scope and next steps

## Current limitations
SQLite is the only database tested. Explainable fraud rules are the next milestone. Authentication, the frontend, LLM integration, routing, approvals and payment execution remain future work. See the [project roadmap](docs/phase-1.md).
