"""
Memory skill. This is what makes 'always assume UPI unless I say cash' or
'default atta = Aashirvaad 5kg' survive a /new chat: preferences live in
SQLite, not in conversation history. agent/control_loop.py loads all of
these into the system prompt on every single turn (see build_system_prompt),
regardless of which chat/session the message is on — that's the whole
mechanism, no vector DB or special 'memory service' needed for a single-shop bot.
"""
from db.database import get_conn


def set_preference(key, value):
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO preferences (key, value) VALUES (?, ?)
               ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=datetime('now')""",
            (key, value),
        )
        return {"key": key, "value": value, "status": "saved"}


def get_all_preferences():
    with get_conn() as conn:
        rows = conn.execute("SELECT key, value FROM preferences").fetchall()
        return {r["key"]: r["value"] for r in rows}


def get_preference(key, default=None):
    with get_conn() as conn:
        row = conn.execute("SELECT value FROM preferences WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default
