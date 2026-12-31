"""登录鉴权：HMAC 签名 Cookie 会话，身份取自数据库用户。"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Any

from fastapi import HTTPException, Request

from .config import get_settings

COOKIE_NAME = "agent_session"
_FALLBACK_SECRET = secrets.token_hex(32)


def _secret() -> bytes:
    return (get_settings().session_secret or _FALLBACK_SECRET).encode("utf-8")


def _sign(raw: str) -> str:
    return hmac.new(_secret(), raw.encode("utf-8"), hashlib.sha256).hexdigest()


def create_token(*, user_id: int, phone: str) -> str:
    ttl = max(1, get_settings().session_ttl_hours) * 3600
    payload = {"uid": int(user_id), "phone": phone, "exp": int(time.time()) + ttl}
    raw = base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8")).decode("ascii").rstrip("=")
    return f"{raw}.{_sign(raw)}"


def verify_token(token: str | None) -> dict[str, Any] | None:
    if not token or "." not in token:
        return None
    raw, signature = token.rsplit(".", 1)
    if not hmac.compare_digest(signature, _sign(raw)):
        return None
    try:
        padded = raw + "=" * (-len(raw) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
    except (ValueError, json.JSONDecodeError):
        return None
    if int(payload.get("exp", 0)) < int(time.time()):
        return None
    if not payload.get("uid") or not payload.get("phone"):
        return None
    return payload


def current_user(request: Request) -> dict[str, Any] | None:
    return verify_token(request.cookies.get(COOKIE_NAME))


def require_user(request: Request) -> dict[str, Any]:
    """接口依赖：未登录直接 401（前端会跳转到登录页）。"""
    claims = current_user(request)
    if not claims:
        raise HTTPException(status_code=401, detail="登录已过期，请重新登录")
    return claims
