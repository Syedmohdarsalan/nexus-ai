# NEXUS AI milestones

## Available locally

| Milestone | Working behavior |
| --- | --- |
| Invoice API | Create, retrieve and list invoices in SQLite. Amounts use integer paise or cents. The invoice ID remains stable across repeated imports. |
| CSV preview and import | Preview normalizes records and reports rejected lines. A separate import saves valid invoices in one transaction and skips stored vendor/invoice pairs. The browser supports file upload, a downloadable sample and navigation into the review queue. |
| Explainable risk rules | Each invoice is checked for a high amount and a spike against earlier same-vendor, same-currency history. Flags expose the observed amount, threshold and policy version. |
| Review queue | Filter by priority, currency and review state. Inspect a single invoice or page through the sorted queue. The read-only presentation dataset has 12,000 synthetic invoices across 245 suppliers. |
| Reviewer decisions | Escalate, clear and reopen invoices. Each new event retains its signed-in reviewer, note, UTC timestamp, version and risk evidence. Identical retries reuse the event and conflicting writes receive HTTP 409. |
| Payment fee comparison | Compare three simulated offers for a live or demo invoice. A one-to-five-day deadline filters eligible offers. The panel shows settlement times, estimated fees and savings against the fastest eligible option. |
| Private team workspace | One installation serves one shared ledger. Administrators manage viewer, reviewer and administrator accounts. Live data requires a session, while synthetic demo browsing is public on the local server. |
| Customer support and sign-up | Customers register and follow their own ticket history. Reviewers and administrators manage the inbox. |
| Grounded local assistant | Public guidance, demo comparisons, authorized invoice facts and support statuses have source links. The interface identifies local model and fallback answers. |
| Offline risk evaluation | A reproducible chronological benchmark compares Isolation Forest with the existing rules, with precision, recall, confusion counts and a visible Risk lab. |

The browser walkthrough starts with the eight-row CSV and ends with a recorded decision. [Run the app and follow the walkthrough](../README.md#import-and-review-the-sample) · [Synthetic dataset and query benchmarks](demo-store.md)

## Remaining product roadmap

| Planned area | Intended result |
| --- | --- |
| Labeled pilot evaluation | Evaluate on independently labeled, de-identified pilot invoices. Review misses, false alerts and reviewer capacity before considering operational use. |
| Payment reliability and routing | Model provider reliability and variable settlement times, then evaluate routing decisions against measured outcomes. |
| Assistant evaluation | Measure answer relevance and evidence coverage on a fixed set of customer and employee questions. |

Payment execution, a payment-provider integration and a production deployment remain future work. The current review decision records a human judgment about an invoice.
