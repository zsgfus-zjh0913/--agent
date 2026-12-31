"""对话历史：会话与消息持久化（落在应用库 data/app.db，可写）。"""

from __future__ import annotations

import json
import sqlite3
import time
from typing import Any

from .users import get_auth_connection

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS conversations (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL,
    title      TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_conversations_user ON conversations (user_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS messages (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER NOT NULL,
    role            TEXT NOT NULL,
    payload         TEXT NOT NULL,
    created_at      INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_conversation ON messages (conversation_id, id);
"""

MAX_TITLE_LENGTH = 24


def init_conversation_db() -> None:
    conn = get_auth_connection()
    try:
        conn.executescript(SCHEMA_SQL)
        conn.commit()
    finally:
        conn.close()


def _now() -> int:
    return int(time.time())


def create_conversation(user_id: int, title: str = "新对话") -> dict[str, Any]:
    now = _now()
    conn = get_auth_connection()
    try:
        cursor = conn.execute(
            "INSERT INTO conversations (user_id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (user_id, title[:MAX_TITLE_LENGTH], now, now),
        )
        conn.commit()
        conversation_id = int(cursor.lastrowid)
    finally:
        conn.close()
    return {"id": conversation_id, "title": title, "updated_at": now}


def list_conversations(user_id: int, limit: int = 60) -> list[dict[str, Any]]:
    conn = get_auth_connection()
    try:
        rows = conn.execute(
            "SELECT id, title, created_at, updated_at FROM conversations "
            "WHERE user_id = ? ORDER BY updated_at DESC LIMIT ?",
            (user_id, limit),
        ).fetchall()
    finally:
        conn.close()
    return [dict(row) for row in rows]


def get_conversation(conversation_id: int, user_id: int) -> dict[str, Any] | None:
    conn = get_auth_connection()
    try:
        row = conn.execute(
            "SELECT id, user_id, title, created_at, updated_at FROM conversations "
            "WHERE id = ? AND user_id = ?",
            (conversation_id, user_id),
        ).fetchone()
    finally:
        conn.close()
    return dict(row) if row else None


def list_messages(conversation_id: int) -> list[dict[str, Any]]:
    conn = get_auth_connection()
    try:
        rows = conn.execute(
            "SELECT role, payload, created_at FROM messages WHERE conversation_id = ? ORDER BY id",
            (conversation_id,),
        ).fetchall()
    finally:
        conn.close()

    messages: list[dict[str, Any]] = []
    for row in rows:
        try:
            payload = json.loads(row["payload"])
        except json.JSONDecodeError:
            continue
        messages.append({"role": row["role"], "payload": payload, "created_at": row["created_at"]})
    return messages


def append_message(conversation_id: int, role: str, payload: dict[str, Any]) -> None:
    conn = get_auth_connection()
    try:
        conn.execute(
            "INSERT INTO messages (conversation_id, role, payload, created_at) VALUES (?, ?, ?, ?)",
            (conversation_id, role, json.dumps(payload, ensure_ascii=False), _now()),
        )
        conn.execute(
            "UPDATE conversations SET updated_at = ? WHERE id = ?", (_now(), conversation_id)
        )
        conn.commit()
    finally:
        conn.close()


def ensure_title(conversation_id: int, question: str) -> None:
    """首条提问时把「新对话」换成问题摘要。"""
    conn = get_auth_connection()
    try:
        row = conn.execute(
            "SELECT title FROM conversations WHERE id = ?", (conversation_id,)
        ).fetchone()
        if row and row["title"] in ("新对话", ""):
            title = question.strip().replace("\n", " ")[:MAX_TITLE_LENGTH] or "新对话"
            conn.execute("UPDATE conversations SET title = ? WHERE id = ?", (title, conversation_id))
            conn.commit()
    finally:
        conn.close()


def delete_conversation(conversation_id: int, user_id: int) -> bool:
    conn = get_auth_connection()
    try:
        cursor = conn.execute(
            "DELETE FROM conversations WHERE id = ? AND user_id = ?", (conversation_id, user_id)
        )
        conn.execute("DELETE FROM messages WHERE conversation_id = ?", (conversation_id,))
        conn.commit()
        return cursor.rowcount > 0
    finally:
        conn.close()
