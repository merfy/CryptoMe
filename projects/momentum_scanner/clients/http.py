"""标准库实现的 JSON GET / POST，带重试与退避。

刻意不依赖 requests：main.py 要保持零第三方依赖。
"""

from __future__ import annotations

import gzip
import json
import time
import http.client
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Mapping, Optional, Sequence

from projects.momentum_scanner.config import settings

Fetcher = Callable[[str, Mapping[str, Any], float, Optional[str]], Any]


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
) -> Any:
    """发一个已经拼好的请求，按 HTTP_MAX_RETRIES 重试并解出 JSON。

    GET / POST 共用这一份：gzip 和「4xx 里只有 429 值得重试」这两条规则写在
    两处的话，迟早只改一处。
    """
    handlers: list[urllib.request.BaseHandler] = []
    if proxy:
        handlers.append(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    opener = urllib.request.build_opener(*handlers)

    last_error: Exception | None = None
    for attempt in range(settings.HTTP_MAX_RETRIES):
        try:
            with opener.open(request, timeout=timeout) as response:
                payload = response.read()
                if (response.headers.get("Content-Encoding") or "").lower() == "gzip":
                    payload = gzip.decompress(payload)
                return json.loads(payload.decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            # 4xx 里只有 429 值得重试，其余重试没有意义。
            if exc.code != 429 and 400 <= exc.code < 500:
                raise HttpError(request.full_url, exc.code, body) from exc
            last_error = HttpError(request.full_url, exc.code, body)
        except (
            urllib.error.URLError,
            TimeoutError,
            json.JSONDecodeError,
            # 代理/网络中途把响应截断（IncompleteRead 是 HTTPException 的子类），
            # 以及连接被重置。这类失败重试一次基本就好了，不该整轮扫描报废。
            http.client.HTTPException,
            ConnectionResetError,
        ) as exc:
            last_error = exc

        if attempt < settings.HTTP_MAX_RETRIES - 1:
            time.sleep(settings.HTTP_BACKOFF_SECONDS * (2**attempt))

    raise RuntimeError(f"{request.get_method()} {request.full_url} failed after retries: {last_error}") from last_error


def _base_headers() -> dict[str, str]:
    return {
        "Accept": "application/json",
        "User-Agent": "crypto-momentum-scanner/1.0",
        # 必须显式要 gzip：不带这个头时 Binance 的 /api/v3/exchangeInfo 会原样吐
        # 17.7 MB（实测 30 秒只下到 1.5 MB，整轮扫描光这一条就超过 600 秒超时）。
        # 带上之后同一个响应 324 KB / 1.6 秒。服务端不给压缩就还是明文，下面按
        # Content-Encoding 判断。
        "Accept-Encoding": "gzip",
    }


def get_json(
    url: str,
    params: Mapping[str, Any] | None = None,
    timeout: float = settings.HTTP_TIMEOUT_SECONDS,
    proxy: str | None = None,
    headers: Mapping[str, str] | None = None,
) -> Any:
    query = urllib.parse.urlencode(
        {k: v for k, v in (params or {}).items() if v is not None}
    )
    full_url = f"{url}?{query}" if query else url

    request_headers = _base_headers()
    # 鉴权之类只能走请求头的参数（CoinGecko 的 Demo key 就是）。
    request_headers.update(headers or {})

    request = urllib.request.Request(full_url, headers=request_headers)
    return _request_json(request, timeout, proxy)


def post_json(
    url: str,
    payload: Any,
    timeout: float = settings.HTTP_TIMEOUT_SECONDS,
    proxy: str | None = None,
    headers: Mapping[str, str] | None = None,
) -> Any:
    """POST 一段 JSON。用法和 ``get_json`` 一致，只是没有 query。"""
    request_headers = _base_headers()
    request_headers["Content-Type"] = "application/json"
    request_headers.update(headers or {})

    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=request_headers,
        method="POST",
    )
    return _request_json(request, timeout, proxy)


def get_json_batch(
    url: str,
    params: Mapping[str, Any],
    timeout: float = settings.HTTP_TIMEOUT_SECONDS,
    proxy: str | None = None,
) -> Any:
    """GET 一个只需要单次请求的地址（占位，留给后续分页实现）。"""
    return get_json(url, params, timeout=timeout, proxy=proxy)


def klines_paginated(
    symbol: str,
    interval: str,
    end_time_ms: int,
    total: int,
    page_limit: int,
    fetch: Fetcher,
) -> Sequence[list]:
    """向前翻页拉取 total 根 K 线，返回按时间升序排列的结果。"""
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
