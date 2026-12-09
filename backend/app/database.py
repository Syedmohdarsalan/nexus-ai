"""Database engine and one database session per API request."""
import os
from pathlib import Path
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from .private_store import private_database

# Seconds a writer waits for another writer before SQLite reports "database is locked".
SQLITE_BUSY_SECONDS = 15


@event.listens_for(Engine, "connect")
def _configure_sqlite(dbapi_connection, _record):
    """Enforce declared foreign keys and let concurrent requests wait for the write lock."""
    if type(dbapi_connection).__module__.split(".")[0] not in {"sqlite3", "pysqlite2"}:
        return
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA foreign_keys = ON")
        cursor.execute(f"PRAGMA busy_timeout = {SQLITE_BUSY_SECONDS * 1000}")
        # Readers no longer wait for writers. In-memory databases keep their own journal mode.
        cursor.execute("PRAGMA journal_mode = WAL")
    finally:
        cursor.close()


def _normalise(url: str | None) -> str | None:
    """Neon/Vercel give postgres:// URLs; SQLAlchemy needs the psycopg driver named."""
    if url and url.startswith(("postgres://", "postgresql://")):
        return "postgresql+psycopg://" + url.split("://", 1)[1]
    return url


DATABASE_URL = _normalise(os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL"))
if not DATABASE_URL:
    db_path = private_database(Path(__file__).resolve().parents[1] / "nexus.db")
    DATABASE_URL = f"sqlite:///{db_path.as_posix()}"
if DATABASE_URL.startswith("sqlite"):
    options = {"connect_args": {"check_same_thread": False, "timeout": SQLITE_BUSY_SECONDS}}
else:
    # Serverless: few connections per instance, drop dead ones, recycle before the pooler does.
    options = {"pool_size": 2, "max_overflow": 3, "pool_pre_ping": True, "pool_recycle": 240}
engine = create_engine(DATABASE_URL, **options)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

class Base(DeclarativeBase):
    pass

def get_db():
    with SessionLocal() as session:
        yield session
