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


DATABASE_URL = os.getenv("DATABASE_URL")
if not DATABASE_URL:
    db_path = private_database(Path(__file__).resolve().parents[1] / "nexus.db")
    DATABASE_URL = f"sqlite:///{db_path.as_posix()}"
options = ({"connect_args": {"check_same_thread": False, "timeout": SQLITE_BUSY_SECONDS}}
           if DATABASE_URL.startswith("sqlite") else {})
engine = create_engine(DATABASE_URL, **options)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

class Base(DeclarativeBase):
    pass

def get_db():
    with SessionLocal() as session:
        yield session
