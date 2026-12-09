"""Vercel entry point. Vercel imports `app` from this file.

Set in Vercel → Project → Settings → Environment Variables:
  DATABASE_URL       Postgres URL (added automatically when you connect Neon)
  NEXUS_SETUP_TOKEN  random code, 16+ characters, to create the first admin
  ANTHROPIC_API_KEY  optional, turns on the AI agent in the assistant
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))

# Vercel's edge sets X-Forwarded-Proto/For itself, so it is safe to read them.
os.environ.setdefault("NEXUS_TRUST_PROXY", "1")
# Only /tmp is writable on Vercel; the read-only synthetic demo store is rebuilt there per instance.
os.environ.setdefault("NEXUS_DEMO_DIR", "/tmp/nexus-demo")

if not (os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL")):
    raise RuntimeError(
        "DATABASE_URL is not set. In Vercel, open Storage, connect a Neon Postgres database "
        "to this project, then redeploy."
    )


def _migrate() -> None:
    """Bring the schema to the latest version. An advisory lock lets only one instance migrate."""
    from alembic import command
    from alembic.config import Config

    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND / "alembic"))
    command.upgrade(config, "head")


if os.getenv("NEXUS_SKIP_MIGRATIONS") != "1":
    _migrate()

from app.main import app  # noqa: E402,F401  (Vercel looks for this name)
