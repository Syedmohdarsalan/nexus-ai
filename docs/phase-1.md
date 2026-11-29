# Invoice intake roadmap

## Available locally

- **Phase 1.1 · Invoice API.** Create, list and retrieve invoices backed by SQLite. New invoices enter `pending_review`. The database enforces a unique vendor name and invoice number pair.
- **Phase 2.1 · CSV preview.** Upload synthetic invoices to validate them in bulk and see which rows need corrections. The preview checks duplicates within that upload and leaves the invoice database untouched. See the [example and expected results](../README.md#preview-a-csv).
- **Phase 2.2 · CSV import.** Save validated rows in SQLite as `pending_review`. The import skips vendor and invoice number pairs already on file, ignoring letter case and surrounding spaces. Repeating a successful upload leaves the invoice count unchanged. See the [import example](../README.md#import-a-csv-into-sqlite).
- **Phase 2.3 · Explainable risk assessments.** Use `GET /api/v1/invoices/{invoice_id}/risk` to inspect an invoice's priority and the amounts behind each flag. The demo policy flags a large amount or an amount at least three times the vendor's historical median. Two flags give high priority, one requests review and zero gives routine priority. See the [currency thresholds and history rules](../README.md#how-review-priority-works).
- **Phase 2.4 · Invoice review dashboard.** Open `GET /review` to filter the queue by priority and currency, select an invoice and inspect its evidence. `GET /api/v1/review-queue` supplies the list. Choose **Local database** for saved invoices or **Demo data** for a separate read-only sample. A human reviewer can inspect both sources without changing invoice status. See the [dashboard walkthrough](../README.md#review-invoices).

`amount_minor` stores positive integer paise or cents in INR, USD or EUR. For example, ₹25,000 is `2500000` paise.

## Next steps

The next milestone is recording a reviewer's decision and note in an audit history so the team can see how each flagged invoice was handled.
