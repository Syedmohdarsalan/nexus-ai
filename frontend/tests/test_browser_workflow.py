"""Exercise invoice intake and review in a real browser against an isolated database."""
import os
from pathlib import Path
from secrets import token_urlsafe
import socket
import threading
import time

import pytest
import uvicorn
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app import database
from app.main import app

playwright = pytest.importorskip("playwright.sync_api", reason="Install frontend/requirements-test.txt for browser tests")
BACKEND = Path(__file__).resolve().parents[2] / "backend"


@pytest.fixture
def local_app(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{(tmp_path / 'browser.db').as_posix()}")
    monkeypatch.setattr(database, "engine", engine)
    command.upgrade(Config(str(BACKEND / "alembic.ini")), "head")

    def session():
        with Session(engine) as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, database.get_db, session)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning", ws="none"))
        worker = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        worker.start()
        try:
            deadline = time.monotonic() + 10
            while not server.started:
                if not worker.is_alive() or time.monotonic() > deadline:
                    pytest.fail("The isolated browser test server did not start")
                time.sleep(0.03)
            yield f"http://127.0.0.1:{port}"
        finally:
            server.should_exit = True
            worker.join(timeout=10)
            engine.dispose()


@pytest.mark.parametrize("engine", ["chromium", "firefox", "webkit"])
def test_invoice_review_in_browser(engine, local_app):
    with playwright.sync_playwright() as browsers:
        options = {}
        if engine == "chromium" and os.environ.get("NEXUS_TEST_CHROMIUM_CHANNEL"):
            options["channel"] = os.environ["NEXUS_TEST_CHROMIUM_CHANNEL"]
        browser = getattr(browsers, engine).launch(**options)
        try:
            page = browser.new_page(base_url=local_app)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            # No credentials have been provisioned on this disposable installation.
            assert page.request.get("/api/v1/invoices").status == 401
            page.goto("/")
            playwright.expect(page.locator("#demo-note")).to_be_visible()
            page.goto("/intake")
            playwright.expect(page.locator("#auth-form")).to_be_visible()
            password = token_urlsafe(24)
            page.locator("#auth-username").fill("Taylor.Shah")
            page.locator("#auth-password").fill(password)
            page.locator("#auth-submit").click()
            playwright.expect(page.locator("#use-sample")).to_be_visible()
            for width, height in [(320, 640), (390, 844), (768, 1024), (1024, 768), (1440, 900), (1920, 1080)]:
                page.set_viewport_size({"width": width, "height": height})
                page.goto("/account")
                playwright.expect(page.locator("#team-list li").first).to_contain_text("Taylor.Shah")
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (engine, width, "account")
                page.goto("/risk-lab")
                playwright.expect(page.locator("#lab-total")).to_have_text("2,400")
                playwright.expect(page.locator("#lab-counts tr").first).to_contain_text("96")
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (engine, width, "risk lab")
                page.goto("/review?source=demo")
                page.locator('.metric[data-priority="high"]').click()
                playwright.expect(page.locator("#priority")).to_have_value("high")
                row = page.locator(".row").first
                row.click()
                playwright.expect(page.locator("#event-list li").first).to_contain_text("Mira Shah")
                page.locator(".payment-scenario > summary").click()
                playwright.expect(page.locator(".scenario-saving-value")).to_contain_text("55.50")
                page.locator(".scenario-deadline").select_option("5")
                playwright.expect(page.locator(".scenario-saving-value")).to_contain_text("95.79")
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (engine, width, "review")
                if page.locator("#back-to-queue").is_visible():
                    page.locator("#back-to-queue").click()
                    playwright.expect(row).to_be_visible()
                page.goto("/intake")
                page.locator("#use-sample").click()
                playwright.expect(page.locator("#import-valid")).to_be_enabled()
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (engine, width, "intake")

            # Previewing the file at every width left the database empty.
            assert page.request.get("/api/v1/invoices").json() == []
            with page.expect_response(lambda r: r.url.endswith("/api/v1/invoices/import") and r.request.method == "POST") as imported:
                page.locator("#import-valid").click()
            report = imported.value.json()
            assert (report["imported_count"], report["skipped_count"], report["rejected_count"]) == (5, 0, 3)
            page.locator("#review-invoices").click()
            invoice_id = report["imported_invoices"][0]["id"]
            playwright.expect(page.locator(".detail-id")).to_have_text(report["imported_invoices"][0]["invoice_number"])
            page.locator("#decision-state").select_option("escalated")
            playwright.expect(page.locator("#reviewer")).to_have_value("Taylor.Shah")
            page.locator("#review-note").fill("Requested the delivery receipt for the purchase order.")
            page.locator("#save-decision").click()
            playwright.expect(page.locator("#event-list li").first).to_contain_text("Taylor.Shah")
            page.reload()
            playwright.expect(page.locator("#event-list li").first).to_contain_text("delivery receipt")
            history = page.request.get(f"/api/v1/invoices/{invoice_id}/reviews").json()
            assert (history["state"], history["version"]) == ("escalated", 1)
            page.goto("/account")
            viewer_password = token_urlsafe(24)
            page.locator("#team-username").fill("Demo.Viewer")
            page.locator("#team-password").fill(viewer_password)
            page.locator("#team-role").select_option("viewer")
            page.locator("#team-submit").click()
            playwright.expect(page.locator("#team-list")).to_contain_text("Demo.Viewer")
            page.locator("#sign-out").click()
            page.wait_for_url("**/review?source=demo")
            playwright.expect(page.locator(".row").first).to_be_visible()
            assert page.request.get("/api/v1/invoices").status == 401
            page.goto("/account?next=/intake")
            page.locator("#auth-username").fill("Demo.Viewer")
            page.locator("#auth-password").fill(viewer_password)
            page.locator("#auth-submit").click()
            page.wait_for_url("**/intake")
            playwright.expect(page.locator("#access-panel")).to_be_visible()
            playwright.expect(page.locator("#use-sample")).to_be_hidden()
            assert errors == []
        finally:
            browser.close()
