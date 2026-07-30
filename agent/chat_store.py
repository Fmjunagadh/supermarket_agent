"""
Per-Telegram-chat conversation history, persisted in SQLite so a bot
restart (or redeploy) doesn't wipe out an in-progress bill or context.
This is separate from owner *preferences* (memory_tools.py), which are
global to the store, not per-chat — a preference set in one chat applies
in a brand-new chat too. History here is trimmed to keep token usage sane;
preferences aren't affected by that trim since they're re-injected fresh
into the system prompt every turn.
"""
import json
from db.database import get_conn

MAX_HISTORY_MESSAGES = 40  # keep the tool loop's context bounded


def load_history(chat_id: int) -> list:
    with get_conn() as conn:
        row = conn.execute("SELECT messages_json FROM chat_sessions WHERE chat_id = ?", (chat_id,)).fetchone()
        return json.loads(row["messages_json"]) if row else []


def save_history(chat_id: int, messages: list):
    trimmed = messages[-MAX_HISTORY_MESSAGES:]
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO chat_sessions (chat_id, messages_json, updated_at) VALUES (?, ?, datetime('now'))
               ON CONFLICT(chat_id) DO UPDATE SET messages_json=excluded.messages_json, updated_at=datetime('now')""",
            (chat_id, json.dumps(trimmed)),
        )


def already_processed(update_id: int) -> bool:
    with get_conn() as conn:
        row = conn.execute("SELECT 1 FROM processed_updates WHERE update_id = ?", (update_id,)).fetchone()
        return row is not None


def mark_processed(update_id: int, chat_id: int, summary: str):
    with get_conn() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO processed_updates (update_id, chat_id, result_summary) VALUES (?,?,?)",
            (update_id, chat_id, summary[:500]),
        )
