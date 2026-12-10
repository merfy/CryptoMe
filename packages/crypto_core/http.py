"""Lightweight standard-library HTTP JSON helper with gzip and exponential backoff."""

from __future__ import annotations

import gzip
import http.client
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Mapping, Optional, Sequence

Fetcher = Callable[[str, Mapping[str, Any], float, Optional[str]], Any]

DEFAULT_TIMEOUT_SECONDS = 15.0
DEFAULT_MAX_RETRIES = 4
DEFAULT_BACKOFF_SECONDS = 1.5


class HttpError(RuntimeError):
    def __init__(self, url: str, status: int, body: str) -> None:
        super().__init__(f"HTTP {status} for {url}: {body[:200]}")
        self.url = url
        self.status = status
        self.body = body


def _request_json(
    request: urllib.request.Request,
    timeout: float,
    proxy: str | None,
    max_retries: int = DEFAULT_MAX_RETRIES,
    backoff_seconds: float = DEFAULT_BACKOFF_SECONDS,
) -> Any:
    handlers: list[urllib.request.BaseHandler] = []
    if proxy:
        handlers.append(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    opener = urllib.request.build_opener(*handlers)

    last_error: Exception | None = None
    for attempt in range(max_retries):
        try:
            with opener.open(request, timeout=timeout) as response:
                payload = response.read()
                if (response.headers.get("Content-Encoding") or "").lower() == "gzip":
                    payload = gzip.decompress(payload)
                return json.loads(payload.decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            if exc.code != 429 and 400 <= exc.code < 500:
                raise HttpError(request.full_url, exc.code, body) from exc
            last_error = HttpError(request.full_url, exc.code, body)
        except (
            urllib.error.URLError,
            TimeoutError,
            json.JSONDecodeError,
            http.client.HTTPException,
            ConnectionResetError,
        ) as exc:
            last_error = exc

        if attempt < max_retries - 1:
            time.sleep(backoff_seconds * (2**attempt))

    raise RuntimeError(
        f"{request.get_method()} {request.full_url} failed after retries: {last_error}"
    ) from last_error


def _base_headers(user_agent: str = "cryptome-workbench/2.0") -> dict[str, str]:
    return {
        "Accept": "application/json",
        "User-Agent": user_agent,
        "Accept-Encoding": "gzip",
    }


def get_json(
    url: str,
    params: Mapping[str, Any] | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    proxy: str | None = None,
    headers: Mapping[str, str] | None = None,
    max_retries: int = DEFAULT_MAX_RETRIES,
    backoff_seconds: float = DEFAULT_BACKOFF_SECONDS,
) -> Any:
    query = urllib.parse.urlencode(
        {k: v for k, v in (params or {}).items() if v is not None}
    )
    full_url = f"{url}?{query}" if query else url
    request_headers = _base_headers()
    request_headers.update(headers or {})
    request = urllib.request.Request(full_url, headers=request_headers)
    return _request_json(
        request,
        timeout,
        proxy,
        max_retries=max_retries,
        backoff_seconds=backoff_seconds,
    )


def post_json(
    url: str,
    payload: Any,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    proxy: str | None = None,
    headers: Mapping[str, str] | None = None,
    max_retries: int = DEFAULT_MAX_RETRIES,
    backoff_seconds: float = DEFAULT_BACKOFF_SECONDS,
) -> Any:
    request_headers = _base_headers()
    request_headers["Content-Type"] = "application/json"
    request_headers.update(headers or {})
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=request_headers,
        method="POST",
    )
    return _request_json(
        request,
        timeout,
        proxy,
        max_retries=max_retries,
        backoff_seconds=backoff_seconds,
    )


def klines_paginated(
    symbol: str,
    interval: str,
    end_time_ms: int,
    total: int,
    page_limit: int,
    fetch: Callable[[str, Mapping[str, Any]], Any],
) -> Sequence[list]:
    """Fetch `total` klines backwards from `end_time_ms`, ascending by open_time."""
    collected: list[list] = []
    cursor = end_time_ms
    while len(collected) < total:
        want = min(page_limit, total - len(collected))
        page = fetch(
            "/api/v3/klines",
            {"symbol": symbol, "interval": interval, "limit": want, "endTime": cursor},
        )
        if not page:
            break
        collected = list(page) + collected
        earliest_open = int(page[0][0])
        cursor = earliest_open - 1
    collected.sort(key=lambda candle: candle[0])
    return collected[-total:]
