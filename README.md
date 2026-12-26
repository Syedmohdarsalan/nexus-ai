# NEXUS AI

NEXUS AI is a local finance workspace for invoice review, customer support and a source-backed assistant. One employee team shares the private invoice collection. Customers have a separate, owner-scoped support inbox. The read-only presentation demo contains 12,000 synthetic invoices.

## Run locally

From the repository root, use Python 3.12 or newer. The commands below use PowerShell.

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

On macOS or Linux, use `.venv/bin/python` in place of the Windows executable. Run the migration command again after updating an existing checkout.

## Assistant, support and risk lab

[New customer](http://127.0.0.1:8000/account?mode=signup) · [Existing account](http://127.0.0.1:8000/account?mode=signin) · [Customer support](http://127.0.0.1:8000/support) · [NEXUS assistant](http://127.0.0.1:8000/assistant) · [Risk lab](http://127.0.0.1:8000/risk-lab)

Customers can open and reply to their own tickets. Reviewers and administrators can respond and close or reopen cases. Employee viewers can inspect invoices. A customer can explore the synthetic demo and ask about the status of their own tickets. Employee account creation requires an administrator.

In **Assistant**, choose **Why was NOR-2304 flagged?**, or ask which simulated provider qualifies with a four-day deadline. Each answer links to its source. Staff can choose the workspace source to inspect an authorized invoice by its database ID. The assistant computes financial facts in application code and uses a local model to select supporting evidence. Support questions use permitted statuses and counts. Ticket messages and subjects stay out of the model's evidence packet.

### Run local inference

The website works in evidence mode when the model worker is offline. To enable local inference on a new computer, download the official llama.cpp server for the platform and Qwen's Q4_K_M GGUF weights. From `backend`, start the model in a separate terminal with the paths to those two local files. The launcher binds the worker to loopback. [llama.cpp build b13033](https://github.com/ggml-org/llama.cpp/releases/tag/b13033) · [Qwen model weights](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF)

```powershell
.\.venv\Scripts\python.exe -m app.assistant_runtime --server "C:\models\llama-server.exe" --weights "C:\models\qwen2.5-0.5b-instruct-q4_k_m.gguf"
```

Open the assistant to see the selected answer mode, or inspect [local model status](http://127.0.0.1:8000/api/v1/assistant/status). Model binaries, personal accounts and private databases are installation-specific.

### Evaluate risk models

The **Risk lab** compares the invoice rules and a trained Isolation Forest on the same 2,400 held-out synthetic invoices. The model flagged 96 of the 117 injected anomalies and generated 174 false alerts. The rules flagged 47 and generated 209 false alerts. Both used the same alert budget in the earlier validation period. The operational queue continues to use the documented rules. [Reproduce the experiment](backend/evaluation/README.md)

### Watch and teach the project

- [Assistant, customer support and risk lab walkthrough](docs/showcase/assistant-support-risk-lab.mp4)
- [Invoice intake, review history and payment simulation walkthrough](docs/showcase/invoice-review.mp4)
- [Engineering and interview guide, PDF](docs/showcase/engineering-interview-guide.pdf)

Next milestone: evaluate the model and assistant on independently labeled, de-identified pilot examples. Agree on review capacity, measure false alerts and misses, and test whether cited evidence answers each role's question before changing live decisions.

## Explore the demo

1. Open the demo dashboard and set **Priority** to **High priority**. Select **Northline Freight · NOR-2304**. Its USD 18,450 exceeds the USD 10,000 threshold and is nine times its vendor’s USD 2,050 median. Both flags include the amounts behind the comparison. [Open the demo dashboard](http://127.0.0.1:8000/review?source=demo)
2. Expand **Compare payment options**. With three days allowed, Demo Standard costs USD 55.60 and the fastest eligible option, Demo Express, costs USD 111.10. The simulated fee saving is USD 55.50. Select one day to see only Express qualify. This read-only comparison uses three fictional offers and the invoice's original currency.
3. Read **Decision history** to see the earlier escalation. For a reopened example, set **Priority** to **Needs review** and **Currency** to **EUR**, then select **Vela Scientific · VEL-420**. Its two-event history shows why the invoice returned to the open queue. [Reopened demo history](http://127.0.0.1:8000/api/v1/invoices/13/reviews?source=demo)

The demo has 245 synthetic suppliers across INR, USD and EUR. Its records, example reviewers and decisions live in a dedicated SQLite store. [Demo generation and benchmarks](docs/demo-store.md)

## Set up the private team

Open **Account** directly on the machine running NEXUS AI. The first setup creates the administrator and starts their session. Choose a username of 3–64 characters and a password of 15–128 characters. Return to **Account** to create teammates and assign their roles. [Open account setup](http://127.0.0.1:8000/account)

| Role | Access to the team's shared invoices |
| --- | --- |
| Viewer | Read invoices, risk evidence and decision history. |
| Reviewer | Viewer access plus create invoices, preview and import CSVs, and record decisions. |
| Admin | Reviewer access plus create accounts, change roles, and enable or disable accounts. |

Each installation has one invoice collection. A user’s role controls what they can do across that collection. The initial administrator must be created through a direct loopback connection.

## Import and review the sample

1. Sign in as a reviewer or administrator. Open **Invoice intake** and choose **Use sample CSV**. The preview shows **8 rows, 5 valid, 3 rejected**. Line 7 repeats an invoice, line 8 has a negative amount, and line 9 uses an unsupported currency. Each rejection identifies the physical line to correct. [Open invoice intake](http://127.0.0.1:8000/intake)
2. Select **Import valid invoices** to save the five valid rows in a fresh database. Preview and import the same file again to see **0 saved, 5 already saved and 3 rejected**. Existing invoices retain their IDs. [Download the sample CSV](http://127.0.0.1:8000/intake/sample.csv)
3. Select **Review invoices**, choose **Flagged invoices** and open `INV-105`. On a fresh import its INR 950,000 exceeds the INR 500,000 threshold. **Needs review** reflects one flag. [Open the live dashboard](http://127.0.0.1:8000/review)
4. Choose **Escalate**, enter a note such as “Requested the purchase order for this invoice,” and select **Save decision**. The history records your signed-in username and account ID, a UTC timestamp, the note and the risk assessment. Filter **Review state** to **Escalated** to find the invoice again.

For your own file, use a UTF-8 CSV up to 1 MiB and 5,000 invoice rows with the columns `invoice_number,vendor_name,amount_minor,currency,due_date`. Use positive integer paise or cents, INR/USD/EUR, and dates in `YYYY-MM-DD` format. Preview validates the file in memory. Import skips existing vendor/invoice number pairs after trimming surrounding whitespace and folding case.

## How review works

| Signal | Rule |
| --- | --- |
| High amount | At least INR 500,000, USD 10,000 or EUR 10,000. |
| Vendor spike | At least three times the vendor's median in this currency. The baseline uses the latest 3–20 earlier canonical invoices by intake ID. |

Two flags give **High priority**, one gives **Needs review** and zero gives **Routine**. Results sort by priority, earliest due date and then invoice ID. Workflow state is independent of risk. An invoice starts open and can be escalated, cleared or reopened. Each saved decision adds one versioned event. Retrying the same submission returns its original event. A conflicting edit prompts the reviewer to reload the latest version. These decisions record human review and leave the invoice's `pending_review` payment status intact.

## Private storage and sessions

- By default, Windows stores the live SQLite database at `%LOCALAPPDATA%\NexusAI\private\nexus.db`. macOS uses `~/Library/Application Support/NexusAI/private`; Linux uses `$XDG_DATA_HOME/NexusAI/private/` or `~/.local/share/NexusAI/private/`. An explicit `DATABASE_URL` overrides the default.
- On first use of the default location, NEXUS AI copies an existing `backend/nexus.db` with SQLite's backup API and checks the copy. The original stays in place. Alembic upgrades the private copy and preserves existing invoice IDs and review history. Earlier decisions retain their historical reviewer names.
- Passwords use salted scrypt hashes. The browser receives an eight-hour, HttpOnly, SameSite=Strict session cookie. The server stores a digest of the session token and revokes it on sign-out. Account role or access changes revoke that account's sessions. HTTPS responses mark the cookie Secure.
- The browser sends `X-Nexus-Request: 1` with API writes. The server checks the header and validates the origin when supplied. Live invoice and decision requests require the appropriate session. The command above binds to loopback for local use. [Local API reference](http://127.0.0.1:8000/docs)
- Repeated wrong passwords block that username only from the address that sent them (5 tries in 5 minutes), plus a higher limit of 50 across all addresses. Someone guessing your password cannot lock you out from your own machine.
- Administrators can turn public customer sign-up off under **Account → Workspace settings**.
- SQLite runs with foreign keys enforced, WAL journaling and a 15-second lock wait, so several people can use the workspace at once.

### Serve across a network

To reach the workspace from other machines, put it behind a TLS reverse proxy on the same host that forwards the original `Host` header, and let Uvicorn trust that proxy:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --proxy-headers --forwarded-allow-ips 127.0.0.1
```

The API then sees HTTPS requests and marks the session cookie Secure. Create the first administrator before exposing the server, because setup only works from a direct localhost connection.

## Verification and roadmap

Run the backend tests and the linter from `backend`. GitHub Actions runs the same checks, the migrations and the Chromium browser test on every push.

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pip install ruff
.\.venv\Scripts\python.exe -m ruff check app evaluation tests
```

Browser tests exercise the dashboard and CSV workflow at mobile and desktop widths. [Browser setup and checks](frontend/README.md) · [Implemented milestones and product roadmap](docs/phase-1.md)
