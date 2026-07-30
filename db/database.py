"""
Connection helper. Every write goes through get_conn() which enables
WAL mode + a busy_timeout, so two concurrent writers (a bill finalize and
a stock-in, or two bills) queue instead of corrupting each other rather
than racing on the file. Combined with the CHECK(quantity >= 0) constraint
in schema.sql and the conditional UPDATE in tools/inventory_tools.py,
this is what makes the oversell guard and concurrency handling real
(enforced by SQLite), not something we're hoping the model gets right.
"""
import sqlite3
import os
from contextlib import contextmanager

DB_PATH = os.environ.get("STORE_DB_PATH", os.path.join(os.path.dirname(__file__), "..", "data", "store.db"))
SCHEMA_PATH = os.path.join(os.path.dirname(__file__), "schema.sql")


def init_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    with open(SCHEMA_PATH) as f:
        conn.executescript(f.read())
    conn.commit()
    conn.close()


@contextmanager
def get_conn():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=30000;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    init_db()
    print(f"Initialized DB at {DB_PATH}")
