# Changes in this update

## Fixes
- **Login lockout.** Wrong passwords now count per username *and* address (5 in 5 minutes), with a higher limit of 50 per username across all addresses. A stranger can no longer lock the real user out. (`app/auth_security.py`)
- **Review queue speed.** Live risk assessments are cached per database and only new invoices are assessed on each request. About 36 ms instead of 730 ms with 60,000 invoices. The cache rebuilds itself if stored invoices stop matching. (`app/risk_cache.py`, `app/risk_api.py`)
- **SQLite settings.** Foreign keys are enforced, WAL journaling is on, and writers wait up to 15 seconds for the lock instead of failing. Migrations switch foreign keys off only while tables are rebuilt. (`app/database.py`, `alembic/env.py`)
- **Public sign-up switch.** Administrators can turn customer sign-up off in Account → Workspace settings. New migration `0006_app_settings`, new `GET/PATCH /api/v1/auth/settings`, and `signup_enabled` in the session response.
- **Smaller fixes.** The assistant finds NOR-2304 by invoice number instead of a hard-coded ID. Support timestamps use the same fixed format as review decisions. The demo cache folder is named `NexusAI` like the private store. The model launcher uses `llama-server` on macOS and Linux. Tests no longer create a database in your user data folder. Lint warnings fixed.

## Tooling
- GitHub Actions workflow: ruff, migrations, backend tests on Python 3.12 and 3.13, and the Chromium browser test. (`.github/workflows/ci.yml`)
- `backend/ruff.toml` lint configuration.
- README: Python 3.12+, lockout and sign-up notes, and how to serve over HTTPS behind a reverse proxy.

## Interface (same design, more life)
- Self-hosted DM Sans for text and Manrope for titles and headings, so the typography loads everywhere (it previously fell back to Segoe UI and Georgia).
- `motion.css` and `motion.js`, loaded on every page:
  - Smooth cross-page transitions with the header held in place (View Transitions), and a slim loading bar when you follow a link.
  - Opening sequence: the title unveils, then the subtitle, metrics, and panels rise in order.
  - Counts animate up to their values; metric and Risk lab bars grow in.
  - Invoice, ticket, team and history lists cascade in; details and answers assemble piece by piece.
  - Ambient light drifts across the header; the logo bars rise on load and pulse on hover; nav underlines slide in.
  - Pointer-following light on metric cards and Risk lab panels, lift on hover, press feedback on buttons, a sheen on primary buttons.
  - Loading messages shimmer, errors give a small shake, the high-priority dot pulses.
- Bolder layer, same colours and layout:
  - Page titles drop in letter by letter, wave when hovered, and carry an outlined echo behind them, with an accent rule drawn underneath.
  - Section headings decode themselves from random characters the first time they scroll into view.
  - Metric cards and Risk lab panels tilt in 3D toward the pointer; main buttons lean magnetically toward it.
  - A soft ring follows the mouse, grows over anything clickable, and clicks send out a ripple.
  - Pages open with an iris reveal from the point you clicked; a scroll meter runs along the top.
  - A faint drafting grid, drifting green light and film grain sit behind every page; invoice rows catch a light sweep.
- An opening intro on every page load: the logo bars rise, NEXUS AI flips in letter by letter, then the curtain lifts (click or any key skips it).
- Favicon.
- Everything respects the system "reduce motion" setting.

## Verification
- 127 tests pass (122 backend, 4 evaluation, 1 Chromium browser workflow), and ruff reports no issues.
- Upgrading an existing database from revision 0005 to 0006 keeps its data.
