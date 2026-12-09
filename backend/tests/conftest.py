import os

# Keep test runs away from the private database in the user's data folder.
os.environ.setdefault("DATABASE_URL", "sqlite://")

from contextlib import contextmanager
from secrets import token_urlsafe
from threading import Lock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app


# Set NEXUS_TEST_POSTGRES to a postgres URL to run the API tests against Postgres.
TEST_POSTGRES = os.getenv("NEXUS_TEST_POSTGRES")


def _test_engine():
    if TEST_POSTGRES:
        from app.database import _normalise
        engine = create_engine(_normalise(TEST_POSTGRES))
        Base.metadata.drop_all(engine)
        return engine
    return create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)


@pytest.fixture
def anonymous_client():
    engine = _test_engine()
    Base.metadata.create_all(engine)

    def test_db():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db] = test_db
    try:
        with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 31001)) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def sign_in_owner(client):
    client.headers["X-Nexus-Request"] = "1"
    result = client.post("/api/v1/auth/setup", json={"username": "Isha.Khan", "password": token_urlsafe(26)})
    assert result.status_code == 201, result.text


@pytest.fixture
def client(anonymous_client):
    sign_in_owner(anonymous_client)
    return anonymous_client


@pytest.fixture
def workspace_client():
    """A fresh HTTP client sharing one real session in the test's file-backed database."""
    lock = Lock()
    cookies = {}

    @contextmanager
    def create(**options):
        with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 31002), **options) as instance:
            with lock:
                if not cookies:
                    sign_in_owner(instance)
                    cookies.update(dict(instance.cookies))
                else:
                    instance.cookies.update(cookies)
            instance.headers["X-Nexus-Request"] = "1"
            yield instance
    return create
