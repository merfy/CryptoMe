"""Unified dual-channel Binance market data layer (live spot REST + data.binance.vision archive)."""

from __future__ import annotations

import csv
import io
import os
import time
import urllib.error
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

from crypto_core.http import Fetcher, get_json, klines_paginated
from crypto_core.models import (
    DAY_MS,
    Candle,
    closed_candles,
    parse_candles,
    to_ms,
)
from crypto_core.paths import MARKET_DATA_DIR

BINANCE_BASE_URL = "https://api.binance.com"
VISION_BASE_URL = "https://data.binance.vision"
VISION_MARKET = "spot"
ARCHIVE_START = "2017-08"
DAILY_TAIL_DAYS = 3
KLINE_PAGE_LIMIT = 1000

QUOTE_ASSET = "USDT"
LEVERAGED_TOKEN_SUFFIXES = ("UP", "DOWN", "BULL", "BEAR")
STABLE_BASE_ASSETS = frozenset(
    {
        "USDC", "FDUSD", "TUSD", "USDP", "BUSD", "DAI", "USDD", "USDE",
        "AEUR", "EUR", "EURI", "GBP", "TRY", "BRL", "ARS", "JPY", "ZAR",
        "USD1", "XUSD", "USDS", "PYUSD",
    }
)

CACHE_COLUMNS = (
    "open_time_ms",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "quote_volume",
)

VisionFetcher = Callable[[str], Optional[bytes]]


@dataclass(frozen=True)
class Ticker:
    symbol: str
    last_price: float
    change_pct_24h: float
    quote_volume_24h: float


class BinanceSpotClient:
    """Public Binance spot REST market client."""

    def __init__(
        self,
        base_url: str = BINANCE_BASE_URL,
        proxy: str | None = None,
        fetch: Fetcher | None = None,
        timeout: float = 15.0,
        quote_asset: str = QUOTE_ASSET,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.proxy = (
            proxy
            if proxy is not None
            else (os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy") or None)
        )
        self._injected = fetch
        self.timeout = timeout
        self.quote_asset = quote_asset

    def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        if self._injected is not None:
            return self._injected(self.base_url + path, params or {}, self.timeout, self.proxy)
        return get_json(self.base_url + path, params, timeout=self.timeout, proxy=self.proxy)

    def exchange_info(self) -> dict[str, Any]:
        return self._get("/api/v3/exchangeInfo")

    def spot_usdt_symbols(self, exchange_info: dict[str, Any] | None = None) -> list[str]:
        info = exchange_info if exchange_info is not None else self.exchange_info()
        symbols: list[str] = []
        for entry in info.get("symbols", []):
            if entry.get("status") != "TRADING":
                continue
            if entry.get("quoteAsset") != self.quote_asset:
                continue
            if entry.get("isSpotTradingAllowed") is False:
                continue
            base = entry.get("baseAsset", "")
            if base in STABLE_BASE_ASSETS:
                continue
            if base.endswith(LEVERAGED_TOKEN_SUFFIXES):
                continue
            symbols.append(entry["symbol"])
        return symbols

    def tickers(self) -> dict[str, Ticker]:
        rows = self._get("/api/v3/ticker/24hr")
        result: dict[str, Ticker] = {}
        for row in rows:
            try:
                result[row["symbol"]] = Ticker(
                    symbol=row["symbol"],
                    last_price=float(row["lastPrice"]),
                    change_pct_24h=float(row["priceChangePercent"]),
                    quote_volume_24h=float(row["quoteVolume"]),
                )
            except (KeyError, TypeError, ValueError):
                continue
        return result

    def klines(
        self,
        symbol: str,
        interval: str = "1h",
        limit: int = KLINE_PAGE_LIMIT,
        end_time_ms: int | None = None,
    ) -> Sequence[list]:
        return self._get(
            "/api/v3/klines",
            {"symbol": symbol, "interval": interval, "limit": limit, "endTime": end_time_ms},
        )

    def klines_history(
        self,
        symbol: str,
        interval: str,
        end_time_ms: int,
        total: int,
        page_limit: int = KLINE_PAGE_LIMIT,
    ) -> Sequence[list]:
        return klines_paginated(
            symbol,
            interval,
            end_time_ms,
            total,
            page_limit,
            lambda path, params: self._get(path, params),
        )

    def depth(self, symbol: str, limit: int = 100) -> dict[str, Any]:
        return self._get("/api/v3/depth", {"symbol": symbol, "limit": limit})


def top_of_book(depth: dict[str, Any]) -> tuple[float, float]:
    bids = depth.get("bids") or []
    asks = depth.get("asks") or []
    if not bids or not asks:
        return (float("nan"), float("nan"))
    return (float(bids[0][0]), float(asks[0][0]))


def _month_before(day: date) -> date:
    return date(day.year - 1, 12, 1) if day.month == 1 else date(day.year, day.month - 1, 1)


def _next_month(day: date) -> date:
    return date(day.year + 1, 1, 1) if day.month == 12 else date(day.year, day.month + 1, 1)


def month_strings(start: date, end: date) -> list[str]:
    out: list[str] = []
    cursor = date(start.year, start.month, 1)
    last = date(end.year, end.month, 1)
    while cursor <= last:
        out.append(f"{cursor.year:04d}-{cursor.month:02d}")
        cursor = _next_month(cursor)
    return out


def _first_of(text: str) -> date:
    year, month = text.split("-")[:2]
    return date(int(year), int(month), 1)


def _dedupe_sorted(candles: Sequence[Candle]) -> list[Candle]:
    merged: dict[int, Candle] = {}
    for candle in candles:
        merged[candle.open_time_ms] = candle
    return [merged[key] for key in sorted(merged)]


def _day_text(candle: Candle) -> str:
    return date.fromtimestamp(candle.open_time_ms / 1000).isoformat()


def write_cache(path: Path, candles: Sequence[Candle]) -> None:
    with Path(path).open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(CACHE_COLUMNS)
        for candle in candles:
            writer.writerow(
                [
                    candle.open_time_ms,
                    f"{candle.open:.10g}",
                    f"{candle.high:.10g}",
                    f"{candle.low:.10g}",
                    f"{candle.close:.10g}",
                    f"{candle.volume:.10g}",
                    f"{candle.quote_volume:.10g}",
                ]
            )


def load_cache(path: Path) -> list[Candle]:
    path = Path(path)
    if not path.is_file():
        return []
    with path.open("r", encoding="utf-8", newline="") as handle:
        rows = [row for row in csv.reader(handle) if row]
    if rows and not rows[0][0].replace(".", "", 1).isdigit():
        rows = rows[1:]
    return _dedupe_sorted(
        [
            Candle(
                open_time_ms=to_ms(row[0]),
                open=float(row[1]),
                high=float(row[2]),
                low=float(row[3]),
                close=float(row[4]),
                volume=float(row[5]),
                quote_volume=float(row[6]),
            )
            for row in rows
        ]
    )


class BinanceVisionClient:
    """data.binance.vision archive downloader + local CSV cache."""

    def __init__(
        self,
        base_url: str = VISION_BASE_URL,
        market: str = VISION_MARKET,
        data_dir: Path | None = None,
        proxy: str | None = None,
        timeout: float = 30.0,
        max_retries: int = 4,
        backoff_seconds: float = 1.5,
        workers: int = 6,
        fetch: VisionFetcher | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.market = market
        self.data_dir = Path(data_dir) if data_dir else MARKET_DATA_DIR
        self.proxy = (
            proxy
            if proxy is not None
            else (os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy") or None)
        )
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff_seconds = backoff_seconds
        self.workers = max(1, workers)
        self._injected = fetch
        self.missing: list[str] = []

    def _open(self, url: str) -> bytes | None:
        if self._injected is not None:
            return self._injected(url)
        handlers = []
        if self.proxy:
            handlers.append(urllib.request.ProxyHandler({"http": self.proxy, "https": self.proxy}))
        opener = urllib.request.build_opener(*handlers)
        request = urllib.request.Request(url, headers={"User-Agent": "cryptome-workbench/2.0"})
        last_error: Exception | None = None
        for attempt in range(self.max_retries):
            try:
                with opener.open(request, timeout=self.timeout) as response:
                    return response.read()
            except urllib.error.HTTPError as exc:
                if exc.code == 404:
                    return None
                if exc.code != 429 and 400 <= exc.code < 500:
                    raise
                last_error = exc
            except OSError as exc:
                last_error = exc
            if attempt < self.max_retries - 1:
                time.sleep(self.backoff_seconds * (2**attempt))
        raise RuntimeError(f"GET {url} failed after retries: {last_error}") from last_error

    @staticmethod
    def rows_from_zip(raw: bytes) -> list[list[str]]:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            text = archive.read(archive.namelist()[0]).decode("utf-8")
        rows = [row for row in csv.reader(io.StringIO(text)) if row]
        if rows and not rows[0][0].replace(".", "", 1).isdigit():
            rows = rows[1:]
        return rows

    def _month_url(self, symbol: str, interval: str, ym: str) -> str:
        return (
            f"{self.base_url}/data/{self.market}/monthly/klines/{symbol}/{interval}/"
            f"{symbol}-{interval}-{ym}.zip"
        )

    def _day_url(self, symbol: str, interval: str, day: date) -> str:
        return (
            f"{self.base_url}/data/{self.market}/daily/klines/{symbol}/{interval}/"
            f"{symbol}-{interval}-{day.isoformat()}.zip"
        )

    def _fetch_month(
        self, symbol: str, interval: str, ym: str, current_month: str
    ) -> tuple[list[list[str]], list[str]]:
        raw = self._open(self._month_url(symbol, interval, ym))
        if raw is not None:
            return self.rows_from_zip(raw), []
        if ym == current_month:
            return [], []
        return [], [f"{symbol} {ym}"]

    def _fetch_tail(
        self, symbol: str, interval: str, start_day: date, end_day: date
    ) -> tuple[list[list[str]], list[str]]:
        rows: list[list[str]] = []
        missing: list[str] = []
        day = start_day
        while day <= end_day:
            raw = self._open(self._day_url(symbol, interval, day))
            if raw is None:
                missing.append(f"{symbol} {day.isoformat()}")
            else:
                rows.extend(self.rows_from_zip(raw))
            day += timedelta(days=1)
        return rows, missing

    def download(
        self,
        symbol: str,
        interval: str = "1d",
        start: date | None = None,
        end: date | None = None,
        *,
        today: date | None = None,
        verbose: bool = False,
    ) -> Path:
        today = today or date.today()
        start = start or _first_of(ARCHIVE_START)
        end = min(end or today, today)

        first_of_this_month = date(today.year, today.month, 1)
        last_day_with_data = today - timedelta(days=1)
        monthly_end = first_of_this_month - timedelta(days=1)
        months = month_strings(start, monthly_end) if monthly_end >= start else []

        rows: list[list[str]] = []
        missing: list[str] = []
        current_month = f"{today.year:04d}-{today.month:02d}"
        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            results = pool.map(
                lambda ym: self._fetch_month(symbol, interval, ym, current_month), months
            )
            for month_rows, month_missing in results:
                rows.extend(month_rows)
                missing.extend(month_missing)

        tail_start = max(start, first_of_this_month - timedelta(days=DAILY_TAIL_DAYS))
        if last_day_with_data >= tail_start:
            tail_rows, tail_missing = self._fetch_tail(
                symbol, interval, tail_start, min(end, last_day_with_data)
            )
            rows.extend(tail_rows)
            missing.extend(tail_missing)

        candles = parse_candles(rows)
        if not candles:
            raise RuntimeError(f"{symbol} {interval}: 归档里一根 K 线都没取到")
        candles = _dedupe_sorted(candles)
        path = self.cache_path(symbol, interval)
        path.parent.mkdir(parents=True, exist_ok=True)
        write_cache(path, candles)
        self.missing = missing
        if verbose:
            print(
                f"  {symbol:<12}{len(candles):6d} 根  "
                f"{_day_text(candles[0])} → {_day_text(candles[-1])}  缺失 {len(missing)}"
            )
        return path

    def cache_path(self, symbol: str, interval: str = "1d") -> Path:
        return self.data_dir / "klines" / interval / f"{symbol}.csv"

    def load(self, symbol: str, interval: str = "1d") -> list[Candle]:
        return load_cache(self.cache_path(symbol, interval))

    def candles(
        self,
        symbol: str,
        interval: str = "1d",
        *,
        refresh: bool = True,
        now_ms: int | None = None,
        today: date | None = None,
        verbose: bool = False,
    ) -> list[Candle]:
        today = today or date.today()
        cached = self.load(symbol, interval)
        interval_ms = DAY_MS
        now_ms = now_ms if now_ms is not None else int(time.time() * 1000)

        if cached:
            latest = date.fromtimestamp(cached[-1].open_time_ms / 1000)
            if not refresh or latest >= today - timedelta(days=1):
                return cached
            start = _month_before(date.fromtimestamp(cached[0].open_time_ms / 1000))
        else:
            start = _first_of(ARCHIVE_START)

        self.download(symbol, interval, start=start, today=today, verbose=verbose)
        return closed_candles(self.load(symbol, interval), interval_ms, now_ms)


def list_cached_symbols(
    interval: str = "1d",
    market_data_dir: Path | None = None,
) -> list[str]:
    base = (Path(market_data_dir) if market_data_dir else MARKET_DATA_DIR) / "klines" / interval
    if not base.is_dir():
        return []
    return sorted(path.stem for path in base.glob("*.csv") if path.is_file())


def load_symbol_candles(
    symbol: str,
    interval: str = "1d",
    limit: int = 240,
    *,
    allow_network: bool = False,
    market_data_dir: Path | None = None,
    spot_client: BinanceSpotClient | None = None,
    vision_client: BinanceVisionClient | None = None,
) -> tuple[list[Candle], str]:
    """Load candles from local cache first; optionally fall back to live REST / Vision archive."""
    sym = symbol.strip().upper()
    vision = vision_client or BinanceVisionClient(data_dir=market_data_dir)
    if interval == "1d":
        cached = vision.load(sym, interval)
        if cached:
            return (cached[-limit:] if limit > 0 else cached, "cache")

    if not allow_network:
        return [], "none"

    spot = spot_client or BinanceSpotClient()
    fetch_limit = KLINE_PAGE_LIMIT if interval == "1d" else min(max(limit, 1), KLINE_PAGE_LIMIT)
    try:
        raw = spot.klines(sym, interval=interval, limit=fetch_limit)
        parsed = parse_candles(raw)
        if parsed:
            if interval == "1d":
                now_ms = int(time.time() * 1000)
                closed = closed_candles(parsed, interval_ms=DAY_MS, now_ms=now_ms)
                if closed:
                    cache_file = vision.cache_path(sym, interval)
                    cache_file.parent.mkdir(parents=True, exist_ok=True)
                    write_cache(cache_file, _dedupe_sorted(closed))
            return parsed[-limit:] if limit > 0 else parsed, "binance_spot"
    except Exception:
        pass

    if interval == "1d":
        try:
            vision.download(sym, interval=interval)
            downloaded = vision.load(sym, interval)
            if downloaded:
                return downloaded[-limit:] if limit > 0 else downloaded, "binance_vision"
        except Exception:
            pass

    return [], "none"
