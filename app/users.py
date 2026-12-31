"""用户表：手机号为账号，密码只存 PBKDF2 哈希；独立可写库（业务库是只读的）。"""

from __future__ import annotations

import re
import sqlite3
import time
from typing import Any

from .config import get_settings
from .errors import AgentError
from .passwords import hash_password, verify_password

PHONE_PATTERN = re.compile(r"^1[3-9]\d{9}$")
PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 64

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    phone         TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    nickname      TEXT,
    created_at    INTEGER NOT NULL,
    last_login_at INTEGER
);
CREATE INDEX IF NOT EXISTS idx_users_phone ON users (phone);
"""


class UserError(AgentError):
    """用户输入不合法。"""


class UserExistsError(UserError):
    """手机号已被注册。"""


def validate_phone(phone: str) -> str:
    cleaned = (phone or "").strip().replace(" ", "")
    if not PHONE_PATTERN.match(cleaned):
        raise UserError("请输入正确的 11 位手机号")
    return cleaned


def validate_password(password: str) -> str:
    if len(password) < PASSWORD_MIN_LENGTH:
        raise UserError(f"密码至少 {PASSWORD_MIN_LENGTH} 位")
    if len(password) > PASSWORD_MAX_LENGTH:
        raise UserError(f"密码最长 {PASSWORD_MAX_LENGTH} 位")
    return password


def mask_phone(phone: str) -> str:
    if len(phone) != 11:
        return phone
    return f"{phone[:3]}****{phone[-4:]}"


def get_auth_connection() -> sqlite3.Connection:
    path = get_settings().auth_db_file
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def init_auth_db() -> None:
    conn = get_auth_connection()
    try:
        conn.executescript(SCHEMA_SQL)
        conn.commit()
    finally:
        conn.close()


def create_user(phone: str, password: str) -> dict[str, Any]:
    phone = validate_phone(phone)
    validate_password(password)
    conn = get_auth_connection()
    try:
        conn.execute(
            "INSERT INTO users (phone, password_hash, created_at) VALUES (?, ?, ?)",
            (phone, hash_password(password), int(time.time())),
        )
        conn.commit()
    except sqlite3.IntegrityError as exc:
        raise UserExistsError("该手机号已注册，请直接登录") from exc
    finally:
        conn.close()
    user = get_user_by_phone(phone)
    assert user is not None
    return user


def get_user_by_phone(phone: str) -> dict[str, Any] | None:
    conn = get_auth_connection()
    try:
        row = conn.execute(
            "SELECT id, phone, password_hash, nickname, created_at, last_login_at "
            "FROM users WHERE phone = ?",
            (phone.strip(),),
        ).fetchone()
    finally:
        conn.close()
    return dict(row) if row else None


def authenticate(phone: str, password: str) -> dict[str, Any] | None:
    """校验手机号 + 密码；失败返回 None（不区分账号不存在 / 密码错误）。"""
    user = get_user_by_phone(phone)
    if not user or not verify_password(password, user["password_hash"]):
        return None
    touch_login(user["id"])
    return user


def touch_login(user_id: int) -> None:
    conn = get_auth_connection()
    try:
        conn.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (int(time.time()), user_id))
        conn.commit()
    finally:
        conn.close()
