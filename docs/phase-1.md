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

The browser walkthrough starts with the eight-row CSV and ends with a recorded decision. [Run the app and follow the walkthrough](../README.md#import-and-review-the-sample) · [Synthetic dataset and query benchmarks](demo-store.md)

## Remaining product roadmap

| Planned area | Intended result |
| --- | --- |
| Machine-learning risk scoring | Evaluate a trained model on labeled invoice or transaction data and measure its detection performance. Current risk flags come from explicit rules. |
| Payment reliability and routing | Model provider reliability and variable settlement times, then evaluate routing decisions against measured outcomes. |
| Financial assistant | Explain risks and costs with an LLM using the underlying financial records as evidence. |

Payment execution, a payment-provider integration and a production deployment remain future work. The current review decision records a human judgment about an invoice.
