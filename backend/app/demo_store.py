"""Reproducible, isolated SQLite demo. Run python -m app.demo_store --help."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
from statistics import median
from time import perf_counter

from .review_demo import DEMO_COUNT, demo_invoices, review_events
from .risk import POLICY_VERSION, RiskAssessment
from .risk_history import VendorHistory


DATA_VERSION = 1
APPLICATION_ID = 0x4E584453  # NXDS (NEXUS demo store)
PRIORITIES = ("high", "review", "routine")


def demo_path() -> Path:
    directory = os.getenv("NEXUS_DEMO_DIR")
    cache = os.getenv("LOCALAPPDATA") or os.getenv("XDG_CACHE_HOME") or Path.home() / ".cache"
    root = Path(directory) if directory else Path(cache) / "NexusAI" / "demo"
    return root / f"demo-{DATA_VERSION}-policy-{POLICY_VERSION}.db"


def _records():
    history = VendorHistory()
    for invoice in demo_invoices():
        risk = history.assess_next(invoice)
        events = review_events(invoice)
        yield (invoice.id, risk.currency, PRIORITIES.index(risk.priority), risk.due_date.isoformat(),
               events[-1]["state"] if events else "open", len(events), risk.model_dump_json(),
               json.dumps(events, separators=(",", ":")))


def _ready(connection):
    owner = connection.execute("PRAGMA application_id").fetchone()[0]
    if owner != APPLICATION_ID:
        if owner or connection.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
            raise ValueError("The demo path contains a different database. Choose a separate NEXUS_DEMO_DIR.")
        return False
    return connection.execute("PRAGMA user_version").fetchone()[0] == DATA_VERSION


def _initialize(connection, rebuild):
    # IMMEDIATE serializes builds across workers. The tables, indexes and version
    # marker commit together; a reader never observes a partially populated store.
    with connection:
        connection.execute("BEGIN IMMEDIATE")
        if _ready(connection) and not rebuild:
            return
        connection.execute("DROP TABLE IF EXISTS demo_invoices")
        connection.execute("""
            CREATE TABLE demo_invoices (
                id INTEGER PRIMARY KEY, currency TEXT NOT NULL, rank INTEGER NOT NULL,
                due_date TEXT NOT NULL, state TEXT NOT NULL, version INTEGER NOT NULL,
                assessment TEXT NOT NULL, events TEXT NOT NULL
            )
        """)
        connection.executemany("INSERT INTO demo_invoices VALUES (?, ?, ?, ?, ?, ?, ?, ?)", _records())
        for name, columns in [("rank", "rank, due_date, id"), ("currency", "currency, rank, due_date, id"),
                              ("state", "state, rank, due_date, id"),
                              ("currency_state", "currency, state, rank, due_date, id")]:
            connection.execute(f"CREATE INDEX queue_{name} ON demo_invoices ({columns})")
        if connection.execute("SELECT COUNT(*) FROM demo_invoices").fetchone()[0] != DEMO_COUNT:
            raise RuntimeError("Unexpected synthetic invoice count")
        connection.execute(f"PRAGMA application_id = {APPLICATION_ID}")
        connection.execute(f"PRAGMA user_version = {DATA_VERSION}")


def _connect(rebuild=False):
    path = demo_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=30)
    try:
        with connection:
            connection.execute("BEGIN")
            ready = _ready(connection)
        if rebuild or not ready:
            _initialize(connection, rebuild)
        connection.execute("PRAGMA query_only = ON")
        connection.row_factory = sqlite3.Row
        return connection
    except BaseException:
        connection.close()
        raise


def _project(row):
    return {**json.loads(row["assessment"]), "review_state": row["state"], "review_version": row["version"]}


def demo_detail(invoice_id):
    with closing(_connect()) as db:
        row = db.execute("SELECT assessment, state, version FROM demo_invoices WHERE id = ?", (invoice_id,)).fetchone()
        return _project(row) if row else None


def demo_id_for_number(invoice_number):
    """Find a demo invoice by its number, ignoring case and surrounding spaces."""
    wanted = invoice_number.strip().casefold()
    with closing(_connect()) as db:
        row = db.execute("SELECT id FROM demo_invoices WHERE lower(json_extract(assessment, '$.invoice_number')) = ?",
                         (wanted,)).fetchone()
        return row["id"] if row else None


def demo_history(invoice_id):
    with closing(_connect()) as db:
        row = db.execute("SELECT * FROM demo_invoices WHERE id = ?", (invoice_id,)).fetchone()
        if row is None:
            return None
        risk = json.loads(row["assessment"])
        events = [{**event, "assessment": risk} for event in reversed(json.loads(row["events"]))]
        return {"invoice_id": invoice_id, "state": row["state"], "version": row["version"], "events": events}


def demo_assessments():
    """Compatibility iterator in the original intake order for batch analysis."""
    with closing(_connect()) as db:
        for row in db.execute("SELECT assessment, state, version FROM demo_invoices ORDER BY id"):
            yield RiskAssessment.model_validate_json(row["assessment"]), row["state"], row["version"]


def demo_queue(priority="flagged", currency=None, review_state="all", limit=25, offset=0):
    clauses = ["1 = 1"]
    args = []
    if currency is not None:
        clauses.append("currency = ?")
        args.append(currency)
    if review_state != "all":
        clauses.append("state = ?")
        args.append(review_state)
    scope = " AND ".join(clauses)
    counts = dict.fromkeys(PRIORITIES, 0)
    with closing(_connect()) as db:
        for rank, count in db.execute(f"SELECT rank, COUNT(*) FROM demo_invoices WHERE {scope} GROUP BY rank", args):
            counts[PRIORITIES[rank]] = count
        if priority == "flagged":
            clauses.append("rank < 2")
            total = counts["high"] + counts["review"]
        elif priority == "all":
            total = sum(counts.values())
        else:
            clauses.append("rank = ?")
            args.append(PRIORITIES.index(priority))
            total = counts[priority]
        page = []
        if offset < total:
            query = f"""
                SELECT assessment, state, version FROM demo_invoices WHERE {' AND '.join(clauses)}
                ORDER BY rank, due_date, id LIMIT ? OFFSET ?
            """
            page = [_project(row) for row in db.execute(query, (*args, limit, offset))]
        return {"items": page, "total": total, "counts": counts, "limit": limit, "offset": offset, "source": "demo"}


def main():
    parser = argparse.ArgumentParser(description="Manage the isolated NEXUS AI synthetic demo store.")
    parser.add_argument("command", choices=["build", "rebuild", "benchmark"])
    args = parser.parse_args()
    start = perf_counter()
    with closing(_connect(rebuild=args.command == "rebuild")) as db:
        count = db.execute("SELECT COUNT(*) FROM demo_invoices").fetchone()[0]
    result = {"database": str(demo_path()), "invoices": count, "ready_ms": round((perf_counter() - start) * 1000, 2)}
    if args.command == "benchmark":
        cases = [
            ("default", {}), ("deep_page", {"priority": "all", "offset": 11900, "limit": 100}),
            ("filtered", {"priority": "all", "currency": "INR", "review_state": "cleared"}),
        ]
        result["warm_queue_ms"] = {}
        for label, params in cases:
            demo_queue(**params)
            timings = []
            for _ in range(30):
                start = perf_counter()
                demo_queue(**params)
                timings.append((perf_counter() - start) * 1000)
            timings.sort()
            result["warm_queue_ms"][label] = {"p50": round(median(timings), 2), "p95": round(timings[28], 2)}
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
