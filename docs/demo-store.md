# Synthetic demo database

The demo review queue contains 12,000 synthetic invoices from 245 suppliers in INR, USD and EUR. The original 15 examples retain their invoice IDs, amounts and risk evidence. Invoice 10 shows an escalation, invoice 12 a clearance and invoice 13 a reopened review.

The first demo request builds a dedicated SQLite file from a fixed seed. Each invoice passes through the same risk rules and earlier-invoice history window as a live invoice. The store saves the assessment, synthetic review events and sorting fields. Queue requests use SQLite indexes for filtering and pagination.

On Windows, the default directory is **Local AppData → NEXUS AI → demo**. Other systems use the user cache directory. Set `NEXUS_DEMO_DIR` to choose a different directory. The filename includes the dataset and policy versions. Initial builds and rebuilds use a single transaction.

Run these commands from the backend directory.

```powershell
.\.venv\Scripts\python.exe -m app.demo_store build
.\.venv\Scripts\python.exe -m app.demo_store benchmark
```

`build` prepares the database or reuses the current version. Use `rebuild` to regenerate the same records from the seed. `benchmark` reports readiness time and the median and 95th percentile of 30 warm reads for the default queue, a late page and a filtered view. These timings cover the SQLite query and conversion of its results into queue entries.
