"""Public deployment security helpers: admin token check, rate limiting, compute guard."""

from __future__ import annotations

import hmac
import threading
import time
from collections import deque
from contextlib import contextmanager
from typing import Iterator

from fastapi import HTTPException, Request

from crypto_core.auth_store import AuthUser
from crypto_core.runtime_config import RuntimeConfig


def client_ip_from_request(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        first = forwarded.split(",")[0].strip()
        if first:
            return first
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def is_admin_request(
    request: Request,
    cfg: RuntimeConfig,
    user: AuthUser | None = None,
) -> bool:
    if user is not None and user.role == "admin":
        return True
    if not cfg.admin_token:
        return False
    provided = request.headers.get("x-admin-token")
    if not provided:
        return False
    return hmac.compare_digest(provided.strip(), cfg.admin_token)


def enforce_admin_in_public_mode(
    request: Request,
    cfg: RuntimeConfig,
    user: AuthUser | None = None,
) -> None:
    if cfg.public_mode and not is_admin_request(request, cfg, user=user):
        raise HTTPException(
            status_code=403,
            detail="公开只读模式下禁止手动触发，请等待后台自动更新",
        )


class SlidingWindowRateLimiter:
    """Thread-safe per-IP sliding window rate limiter."""

    def __init__(self, max_requests: int, window_sec: float = 60.0) -> None:
        self.max_requests = max(1, int(max_requests))
        self.window_sec = max(1.0, float(window_sec))
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = {}
        self._ops = 0

    def check(self, client_ip: str) -> bool:
        now = time.monotonic()
        cutoff = now - self.window_sec
        with self._lock:
            self._ops += 1
            if self._ops % 256 == 0:
                stale_keys = [
                    k for k, q in self._hits.items() if not q or q[-1] < cutoff
                ]
                for k in stale_keys:
                    del self._hits[k]

            q = self._hits.get(client_ip)
            if q is None:
                q = deque()
                self._hits[client_ip] = q
            while q and q[0] < cutoff:
                q.popleft()
            if len(q) >= self.max_requests:
                return False
            q.append(now)
            return True


class ComputeGuard:
    """Enforces sliding-window RPM and bounded concurrency on heavy compute endpoints."""

    def __init__(self, limiter: SlidingWindowRateLimiter, max_concurrent: int) -> None:
        self.limiter = limiter
        self._semaphore = threading.BoundedSemaphore(max(1, int(max_concurrent)))

    @contextmanager
    def acquire(self, client_ip: str) -> Iterator[None]:
        if not self.limiter.check(client_ip):
            raise HTTPException(
                status_code=429,
                detail="请求过于频繁，请稍后再试",
            )
        acquired = self._semaphore.acquire(blocking=False)
        if not acquired:
            raise HTTPException(
                status_code=429,
                detail="服务器计算队列繁忙，请稍后重试",
            )
        try:
            yield
        finally:
            self._semaphore.release()
