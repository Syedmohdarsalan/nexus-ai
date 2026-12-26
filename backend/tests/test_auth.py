from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import hashlib
from pathlib import Path
import secrets
from threading import Barrier

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, func, inspect, select, update
from sqlalchemy.orm import Session

from app import database
from app.auth import SESSION_COOKIE
from app.auth_security import ACCOUNT_LIMIT
from app.database import get_db
from app.main import app
from app.models import LoginThrottle, UserAccount, UserSession


AUTH = "/api/v1/auth"
LOCAL = "http://127.0.0.1"
CSRF = {"X-Nexus-Request": "1"}


def credentials(username="First.Owner"):
    return {"username": username, "password": secrets.token_urlsafe(24)}


def post(client, endpoint, payload):
    return client.post(f"{AUTH}/{endpoint}", json=payload, headers=CSRF)


@contextmanager
def store():
    scope = app.dependency_overrides[get_db]()
    try:
        yield next(scope)
    finally:
        scope.close()


def test_initial_session_and_private_account_directory(anonymous_client):
    client = anonymous_client
    assert client.get(f"{AUTH}/session").json() == {"authenticated": False, "setup_required": True, "user": None, "signup_enabled": True, "setup_code_required": False}
    assert client.get(f"{AUTH}/users").status_code == 401
    assert post(client, "users", {**credentials(), "role": "admin"}).status_code == 401


@pytest.mark.parametrize("headers", [
    {}, {**CSRF, "Origin": "null"}, {**CSRF, "Origin": "http://localhost"},
    {**CSRF, "Host": "outside.example", "Origin": "http://outside.example"},
    {**CSRF, "Forwarded": "for=127.0.0.1"}, {**CSRF, "X-Forwarded-Proto": "http"},
    {**CSRF, "Via": "1.1 gateway"},
])
def test_setup_rejects_cross_origin_and_forwarded_requests(anonymous_client, headers):
    response = anonymous_client.post(f"{AUTH}/setup", json=credentials(), headers=headers)
    assert response.status_code == 403
    assert anonymous_client.get(f"{AUTH}/session").json()["setup_required"]


@pytest.mark.parametrize("peer", ["testclient", "192.0.2.1"])
def test_setup_requires_a_real_loopback_peer(anonymous_client, peer):
    with TestClient(app, base_url=LOCAL, client=(peer, 12345)) as remote:
        assert post(remote, "setup", credentials()).status_code == 403


def test_login_rotates_cookie_and_logout_revokes_it_on_the_server(anonymous_client):
    client = anonymous_client
    owner = credentials()
    response = client.post(f"{AUTH}/setup", json=owner, headers={**CSRF, "Origin": LOCAL})
    assert response.status_code == 201
    assert response.json() == {
        "authenticated": True, "setup_required": False, "user": {"id": 1, "username": owner["username"], "role": "admin"},
        "signup_enabled": True, "setup_code_required": False,
    }
    original = response.cookies[SESSION_COOKIE]
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "path=/" in cookie
    assert post(client, "setup", credentials("Another.Owner")).status_code == 409
    with store() as db:
        session = db.scalar(select(UserSession))
        assert session.token_hash == hashlib.sha256(original.encode()).hexdigest()
        assert original not in session.token_hash
        account = db.get(UserAccount, 1)
        assert owner["password"] not in account.password_hash

    secure_url = "https://127.0.0.1" + AUTH
    result = client.post(secure_url + "/login", json={**owner, "username": owner["username"].upper()}, headers=CSRF)
    assert result.status_code == 200 and "secure" in result.headers["set-cookie"].lower()
    rotated = result.cookies[SESSION_COOKIE]
    assert rotated != original
    with TestClient(app, base_url=LOCAL, client=("127.0.0.1", 12002)) as old:
        old.cookies.set(SESSION_COOKIE, original)
        assert not old.get(f"{AUTH}/session").json()["authenticated"]
    assert client.post(secure_url + "/logout", headers=CSRF).status_code == 204
    client.cookies.clear()
    client.cookies.set(SESSION_COOKIE, rotated)
    assert not client.get(secure_url + "/session").json()["authenticated"]
    with store() as db:
        assert db.scalar(select(func.count()).select_from(UserSession)) == 0


def test_password_salts_access_changes_and_last_admin(anonymous_client):
    client = anonymous_client
    owner = credentials()
    assert post(client, "setup", owner).status_code == 201
    owner_token = client.cookies[SESSION_COOKIE]
    viewer = {**owner, "username": "Invoice.Viewer"}
    created = post(client, "users", {**viewer, "role": "viewer"})
    assert created.status_code == 201
    user_id = created.json()["id"]
    assert created.json() == {"id": user_id, "username": viewer["username"], "role": "viewer", "enabled": True}
    assert post(client, "users", {**viewer, "username": viewer["username"].lower(), "role": "admin"}).status_code == 409
    with store() as db:
        hashes = db.scalars(select(UserAccount.password_hash)).all()
        assert len(set(hashes)) == 2 and all(owner["password"] not in item for item in hashes)
    assert client.patch(f"{AUTH}/users/1", json={"enabled": False}, headers=CSRF).status_code == 409
    assert client.patch(f"{AUTH}/users/1", json={"role": "reviewer"}, headers=CSRF).status_code == 409
    with TestClient(app, base_url=LOCAL, client=("127.0.0.1", 12003)) as member:
        assert post(member, "login", viewer).status_code == 200
        assert member.get(f"{AUTH}/users").status_code == 403
        assert post(member, "users", {**credentials("Extra.User"), "role": "admin"}).status_code == 403
        assert client.patch(f"{AUTH}/users/{user_id}", json={"role": "reviewer"}, headers=CSRF).status_code == 200
        assert not member.get(f"{AUTH}/session").json()["authenticated"]
        assert post(member, "login", viewer).json()["user"]["role"] == "reviewer"
        assert member.patch(f"{AUTH}/users/1", json={"enabled": False}, headers=CSRF).status_code == 403
        assert client.patch(f"{AUTH}/users/{user_id}", json={"enabled": False}, headers=CSRF).status_code == 200
        assert not member.get(f"{AUTH}/session").json()["authenticated"]
        assert post(member, "login", viewer).status_code == 401
        assert client.patch(f"{AUTH}/users/{user_id}", json={"enabled": True}, headers=CSRF).status_code == 200
        assert not member.get(f"{AUTH}/session").json()["authenticated"]
    assert client.cookies[SESSION_COOKIE] == owner_token
    assert all(set(row) == {"id", "username", "role", "enabled"} for row in client.get(f"{AUTH}/users").json())


def test_csrf_expiry_and_generic_login_failure(anonymous_client):
    client = anonymous_client
    owner = credentials()
    assert post(client, "setup", owner).status_code == 201
    assert client.post(f"{AUTH}/logout").status_code == 403
    foreign = {**CSRF, "Origin": "https://unrelated.example"}
    assert client.post(f"{AUTH}/logout", headers=foreign).status_code == 403
    assert client.post(f"{AUTH}/login", json=owner, headers=foreign).status_code == 403
    assert client.get(f"{AUTH}/session").json()["authenticated"]
    with store() as db:
        db.execute(update(UserSession).values(expires_at=0))
        db.commit()
    assert not client.get(f"{AUTH}/session").json()["authenticated"]

    wrong = credentials(owner["username"])
    unknown = post(client, "login", credentials("Unknown.User"))
    assert unknown.status_code == 401
    for _ in range(ACCOUNT_LIMIT):
        denied = post(client, "login", wrong)
        assert denied.status_code == 401 and denied.json() == unknown.json()
    blocked = post(client, "login", owner)
    assert blocked.status_code == 429 and int(blocked.headers["retry-after"]) > 0
    with store() as db:
        buckets = db.scalars(select(LoginThrottle.bucket)).all()
        assert len(buckets) == 5 and all(len(key) == 64 and key.isalnum() for key in buckets)
        db.execute(update(LoginThrottle).values(expires_at=0))
        db.commit()
    assert post(client, "login", owner).status_code == 200


def test_wrong_passwords_from_one_address_do_not_lock_out_others(anonymous_client):
    owner = credentials("Lockout.Owner")
    assert post(anonymous_client, "setup", owner).status_code == 201
    with TestClient(app, base_url=LOCAL, client=("127.0.0.9", 12401)) as attacker:
        attacker.headers["X-Nexus-Request"] = "1"
        codes = [post(attacker, "login", credentials(owner["username"])).status_code for _ in range(ACCOUNT_LIMIT + 1)]
    assert codes[-1] == 429
    with TestClient(app, base_url=LOCAL, client=("127.0.0.10", 12402)) as owner_browser:
        owner_browser.headers["X-Nexus-Request"] = "1"
        assert post(owner_browser, "login", owner).status_code == 200


def test_administrator_can_turn_off_customer_signup(client):
    assert client.get(f"{AUTH}/settings").json() == {"signup_enabled": True}
    assert client.patch(f"{AUTH}/settings", json={"signup_enabled": False}).json() == {"signup_enabled": False}
    assert client.get(f"{AUTH}/session").json()["signup_enabled"] is False
    with TestClient(app, base_url=LOCAL, client=("127.0.0.1", 12403)) as visitor:
        refused = post(visitor, "signup", credentials("New.Customer"))
        assert refused.status_code == 403 and "turned off" in refused.json()["detail"]
    assert client.patch(f"{AUTH}/settings", json={"signup_enabled": True}).json() == {"signup_enabled": True}
    with TestClient(app, base_url=LOCAL, client=("127.0.0.1", 12404)) as visitor:
        assert post(visitor, "signup", credentials("New.Customer")).status_code == 201
        assert visitor.patch(f"{AUTH}/settings", json={"signup_enabled": False}, headers=CSRF).status_code == 403


def test_password_length_errors_omit_secret(anonymous_client):
    invalid = {"username": "First.Owner", "password": secrets.token_hex(3)}
    response = post(anonymous_client, "setup", invalid)
    assert response.status_code == 422 and invalid["password"] not in response.text
    assert anonymous_client.get(f"{AUTH}/session").json()["setup_required"]


def test_login_counters_remain_bounded_for_new_names(anonymous_client, monkeypatch):
    from app import auth_security

    monkeypatch.setattr(auth_security, "MAX_BUCKETS", 3)
    assert post(anonymous_client, "login", credentials("Unknown.One")).status_code == 401
    assert post(anonymous_client, "login", credentials("Unknown.Two")).status_code == 429
    with store() as db:
        assert db.scalar(select(func.count()).select_from(LoginThrottle)) == 3


@pytest.fixture
def migrated_auth_db(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{(tmp_path / 'private.db').as_posix()}")
    monkeypatch.setattr(database, "engine", engine)
    def session():
        with Session(engine) as db:
            yield db
    monkeypatch.setitem(app.dependency_overrides, get_db, session)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    try:
        command.upgrade(config, "0003")
        with engine.begin() as conn:
            conn.exec_driver_sql("""INSERT INTO invoices VALUES
                (41, 'INV-OLD', 'Vendor', 10, 'INR', '2026-11-01', 'pending_review', 'vendor', 'inv-old')""")
            conn.exec_driver_sql("""INSERT INTO invoice_review_events VALUES
                (41, 1, 'escalated', 'Historical Reviewer', 'Requested a receipt.', '2026-11-01T12:00:00Z',
                 '00000000-0000-4000-8000-000000000001', '{"policy_version":"1.0","flags":[]}')""")
        command.upgrade(config, "head")
        yield engine
    finally:
        engine.dispose()


def test_migration_preserves_unattributed_history(migrated_auth_db):
    with migrated_auth_db.connect() as conn:
        event = conn.exec_driver_sql("SELECT reviewer, reviewer_user_id, note, assessment FROM invoice_review_events").one()
        assert tuple(event) == ("Historical Reviewer", None, "Requested a receipt.", '{"policy_version":"1.0","flags":[]}')
        assert conn.exec_driver_sql("SELECT COUNT(*) FROM user_accounts").scalar_one() == 0
    fk = inspect(migrated_auth_db).get_foreign_keys("invoice_review_events")
    assert any(item["constrained_columns"] == ["reviewer_user_id"] and item["referred_table"] == "user_accounts" for item in fk)


def test_concurrent_first_owner_and_last_admin_changes(migrated_auth_db):
    owners = [credentials("Admin.One"), credentials("Admin.Two")]
    gate = Barrier(2)
    def setup_owner(candidate):
        with TestClient(app, base_url=LOCAL, client=("127.0.0.1", 12301)) as browser:
            gate.wait(timeout=10)
            result = post(browser, "setup", candidate)
            return result.status_code, result.cookies.get(SESSION_COOKIE)
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(setup_owner, owners))
    assert sorted(status for status, token in results) == [201, 409]
    first_index = next(i for i, (status, _) in enumerate(results) if status == 201)
    first_cookie = results[first_index][1]
    second = owners[1 - first_index]
    with TestClient(app, base_url=LOCAL, client=("127.0.0.1", 12302)) as admin:
        admin.cookies.set(SESSION_COOKIE, first_cookie, domain="127.0.0.1", path="/")
        result = post(admin, "users", {**second, "role": "admin"})
        assert result.status_code == 201
        second_id = result.json()["id"]
    with TestClient(app, base_url=LOCAL, client=("127.0.0.1", 12303)) as browser:
        second_cookie = post(browser, "login", second).cookies[SESSION_COOKIE]

    def relinquish(account):
        user_id, cookie = account
        with TestClient(app, base_url=LOCAL, client=("127.0.0.1", 12304)) as browser:
            browser.cookies.set(SESSION_COOKIE, cookie, domain="127.0.0.1", path="/")
            gate.wait(timeout=10)
            return browser.patch(f"{AUTH}/users/{user_id}", json={"role": "viewer"}, headers=CSRF).status_code
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(relinquish, [(1, first_cookie), (second_id, second_cookie)])) == [200, 409]
    with Session(migrated_auth_db) as db:
        assert db.scalar(select(func.count()).select_from(UserAccount).where(
            UserAccount.enabled.is_(True), UserAccount.role == "admin",
        )) == 1


SETUP_CODE = "a-long-random-setup-code-0123456789"


@pytest.mark.parametrize("peer", ["192.0.2.1"])
def test_remote_setup_with_server_setup_code(anonymous_client, peer, monkeypatch):
    monkeypatch.setenv("NEXUS_SETUP_TOKEN", SETUP_CODE)
    remote_url = "https://nexus.example.com"
    with TestClient(app, base_url=remote_url, client=(peer, 12345)) as remote:
        assert remote.get(f"{AUTH}/session").json()["setup_code_required"] is True
        headers = {**CSRF, "Origin": remote_url}
        assert remote.post(f"{AUTH}/setup", json=credentials(), headers=headers).status_code == 403
        wrong = {**credentials(), "setup_code": "wrong-code-wrong-code"}
        assert remote.post(f"{AUTH}/setup", json=wrong, headers=headers).status_code == 403
        good = {**credentials(), "setup_code": SETUP_CODE}
        response = remote.post(f"{AUTH}/setup", json=good, headers=headers)
        assert response.status_code == 201
        assert response.json()["user"]["role"] == "admin"
        assert remote.post(f"{AUTH}/setup", json={**credentials("Second.Owner"), "setup_code": SETUP_CODE},
                           headers=headers).status_code == 409


def test_setup_code_attempts_are_throttled(anonymous_client, monkeypatch):
    monkeypatch.setenv("NEXUS_SETUP_TOKEN", SETUP_CODE)
    remote_url = "https://nexus.example.com"
    with TestClient(app, base_url=remote_url, client=("192.0.2.9", 1)) as remote:
        headers = {**CSRF, "Origin": remote_url}
        codes = [remote.post(f"{AUTH}/setup", json={**credentials(), "setup_code": "x" * 20}, headers=headers).status_code
                 for _ in range(ACCOUNT_LIMIT + 1)]
        assert codes[-1] == 429
