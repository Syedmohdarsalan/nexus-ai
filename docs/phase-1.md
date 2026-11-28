# Invoice intake roadmap

## Available locally

- **Phase 1.1 · Invoice API.** Create, list and retrieve invoices backed by SQLite. New invoices enter `pending_review`. The database enforces a unique vendor name and invoice number pair.
- **Phase 2.1 · CSV preview.** Upload synthetic invoices to validate them in bulk and see which rows need corrections. The preview checks duplicates within that upload and leaves the invoice database untouched. See the [example and expected results](../README.md#preview-a-csv).
- **Phase 2.2 · CSV import.** Save validated rows in SQLite as `pending_review`. The import skips vendor and invoice number pairs already on file, ignoring letter case and surrounding spaces. Repeating a successful upload leaves the invoice count unchanged. See the [import example](../README.md#import-a-csv-into-sqlite).

`amount_minor` stores positive integer paise or cents in INR, USD or EUR. For example, ₹25,000 is `2500000` paise.

## Next steps

The next milestone is explainable fraud rules. For example, the high-value invoice in the sample passes format validation. A rule could flag its amount and tell the reviewer why it needs attention.
