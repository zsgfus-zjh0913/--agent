"""登录失败限流：进程内滑动窗口，防止暴力破解。

未引入 Redis，单进程够用；多实例部署时需换成共享存储（Redis）。
"""

from __future__ import annotations

import time
from collections import deque
from threading import Lock

_FAILURES: dict[str, deque[float]] = {}
_LOCK = Lock()
MAX_KEYS = 5000


def _prune(bucket: deque[float], now: float, window: float) -> None:
    while bucket and now - bucket[0] > window:
        bucket.popleft()


def _bucket(key: str) -> deque[float]:
    bucket = _FAILURES.get(key)
    if bucket is None:
        if len(_FAILURES) > MAX_KEYS:
            _FAILURES.clear()
        bucket = deque()
        _FAILURES[key] = bucket
    return bucket


def blocked_seconds(key: str, limit: int, window_seconds: int) -> int:
    """超限时返回还需等待的秒数，未超限返回 0。"""
    if limit <= 0:
        return 0
    now = time.time()
    with _LOCK:
        bucket = _bucket(key)
        _prune(bucket, now, window_seconds)
        if len(bucket) < limit:
            return 0
        return max(1, int(window_seconds - (now - bucket[0])) + 1)


def record_failure(key: str, window_seconds: int) -> None:
    now = time.time()
    with _LOCK:
        bucket = _bucket(key)
        _prune(bucket, now, window_seconds)
        bucket.append(now)


def clear(key: str) -> None:
    with _LOCK:
        _FAILURES.pop(key, None)


def reset() -> None:
    """清空全部计数（测试用）。"""
    with _LOCK:
        _FAILURES.clear()
