"""查询审计：记录每次提问的用户、SQL、返回行数与耗时。"""

from __future__ import annotations

import time
from typing import Any

from .users import get_auth_connection

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS query_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL,
    phone      TEXT NOT NULL,
    question   TEXT NOT NULL,
    sql        TEXT NOT NULL DEFAULT '',
    row_count  INTEGER NOT NULL DEFAULT 0,
    elapsed_ms INTEGER NOT NULL DEFAULT 0,
    status     TEXT NOT NULL DEFAULT 'ok',
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_query_log_user ON query_log (user_id, created_at DESC);
"""


def init_audit_db() -> None:
    conn = get_auth_connection()
    try:
        conn.executescript(SCHEMA_SQL)
        conn.commit()
    finally:
        conn.close()


def _today_start() -> int:
    local = time.localtime()
    return int(
        time.mktime((local.tm_year, local.tm_mon, local.tm_mday, 0, 0, 0, 0, 0, -1))
    )


def record(
    *,
    user_id: int,
    phone: str,
    question: str,
    sql: str = "",
    row_count: int = 0,
    elapsed_ms: int = 0,
    status: str = "ok",
) -> None:
    conn = get_auth_connection()
    try:
        conn.execute(
            "INSERT INTO query_log "
            "(user_id, phone, question, sql, row_count, elapsed_ms, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                int(user_id),
                phone,
                question[:500],
                sql[:4000],
                int(row_count),
                int(elapsed_ms),
                status[:40],
                int(time.time()),
            ),
        )
        conn.commit()
    finally:
        conn.close()


def count_today(user_id: int) -> int:
    conn = get_auth_connection()
    try:
        row = conn.execute(
            "SELECT COUNT(*) FROM query_log WHERE user_id = ? AND created_at >= ?",
            (int(user_id), _today_start()),
        ).fetchone()
        return int(row[0]) if row else 0
    finally:
        conn.close()


def recent(user_id: int, limit: int = 50) -> list[dict[str, Any]]:
    conn = get_auth_connection()
    try:
        rows = conn.execute(
            "SELECT id, question, sql, row_count, elapsed_ms, status, created_at "
            "FROM query_log WHERE user_id = ? ORDER BY id DESC LIMIT ?",
            (int(user_id), int(limit)),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()
