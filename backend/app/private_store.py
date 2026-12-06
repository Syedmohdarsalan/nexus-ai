"""Keep accounts and financial records outside the checkout and its sync folders."""
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import sys
import tempfile


def private_database(legacy: Path) -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    directory = base / "NexusAI" / "private"
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    target = directory / "nexus.db"
    if target.exists():
        return target

    # Publish the first snapshot atomically, so two starting processes cannot replace each other's DB.
    with tempfile.NamedTemporaryFile(dir=directory, prefix=".initial-", suffix=".db", delete=False) as staging:
        temporary = Path(staging.name)
    try:
        if legacy.is_file():
            with closing(sqlite3.connect(legacy.as_uri() + "?mode=ro", uri=True)) as old, closing(sqlite3.connect(temporary)) as new:
                old.backup(new)
                if new.execute("pragma quick_check").fetchone() != ("ok",):
                    raise RuntimeError("The existing invoice database did not pass its integrity check.")
        try:
            if os.name == "nt":
                os.rename(temporary, target)  # On Windows an existing destination raises FileExistsError.
            else:
                os.link(temporary, target)
        except FileExistsError:
            pass
    finally:
        temporary.unlink(missing_ok=True)
    return target
