# Invoice intake roadmap

## Available locally

- **Phase 1.1 · Invoice API.** Create, list and retrieve invoices backed by SQLite. New invoices enter `pending_review`. The database enforces a unique vendor name and invoice number pair.
- **Phase 2.1 · CSV preview.** Upload synthetic invoices to validate them in bulk and see which rows need corrections. The preview checks duplicates within that upload and leaves the invoice database untouched. See the [example and expected results](../README.md#preview-a-csv).

`amount_minor` stores positive integer paise or cents in INR, USD or EUR. For example, ₹25,000 is `2500000` paise.

## Next steps

The next milestone is saving validated CSV rows to SQLite. The import should match vendor and invoice numbers against saved records even when capitalization or surrounding spaces differ. Uploading the same invoices twice should create each record only once.

Explainable fraud rules follow the import. For example, the high-value invoice in the sample passes format validation, and a future rule can flag its amount for review.
