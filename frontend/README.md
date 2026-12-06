# Browser verification

FastAPI serves the responsive workspace from `backend/app/review_ui`. The browser suite starts a real server on a temporary local port with its own migrated SQLite database. It exercises administrator setup, a sample CSV preview and import, a signed review, sign-out and viewer access.

Run from `backend` after installing the backend requirements.

```powershell
.\.venv\Scripts\python.exe -m pip install -r ../frontend/requirements-test.txt
.\.venv\Scripts\python.exe -m playwright install chromium firefox webkit
.\.venv\Scripts\python.exe -m pytest -q ../frontend/tests/test_browser_workflow.py
```

Each engine exercises phone, tablet and desktop viewports from 320 to 1,920 CSS pixels wide. To run Chromium tests against a locally installed Chrome browser, set `NEXUS_TEST_CHROMIUM_CHANNEL=chrome`.
