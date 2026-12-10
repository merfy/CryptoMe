"""Shared market data models and timestamp normalization helpers."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterable, Sequence

HOUR_MS = 3_600_000
DAY_MS = 86_400_000

# Binance vision archives switched open_time from ms (1e12) to us (1e15) in 2025.
MICROSECOND_CUTOFF = 10**14

# Compact UTC snapshot filenames shared by scanner snapshots and TA signals.
SNAPSHOT_NAME_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})T(\d{2})(\d{2})(\d{2})Z$")


@dataclass(frozen=True)
class Candle:
    open_time_ms: int
    open: float
    high: float
    low: float
    close: float
    volume: float
    quote_volume: float


def to_ms(value: Any) -> int:
    """Normalize epoch timestamp to milliseconds (converts microseconds >= 1e14)."""
    number = int(value)
    return number // 1000 if number >= MICROSECOND_CUTOFF else number


def parse_candles(rows: Iterable[Sequence[Any]]) -> list[Candle]:
    """Parse 12-column Binance kline rows (REST or data.binance.vision CSV)."""
    candles: list[Candle] = []
    for row in rows:
        try:
            candles.append(
                Candle(
                    open_time_ms=to_ms(row[0]),
                    open=float(row[1]),
                    high=float(row[2]),
                    low=float(row[3]),
                    close=float(row[4]),
                    volume=float(row[5]),
                    quote_volume=float(row[7]),
                )
            )
        except (IndexError, TypeError, ValueError):
            continue
    return candles


def closed_candles(
    candles: Sequence[Candle],
    interval_ms: int = HOUR_MS,
    now_ms: int | None = None,
) -> list[Candle]:
    """Keep only completed candles.

    If `now_ms` is omitted, drops the trailing candle conservatively (not idempotent:
    call once at data ingestion boundaries).
    """
    if not candles:
        return []
    ordered = sorted(candles, key=lambda c: c.open_time_ms)
    if now_ms is None:
        return ordered[:-1]
    return [c for c in ordered if c.open_time_ms + interval_ms <= now_ms]


def closes_of(candles: Sequence[Candle]) -> list[float]:
    return [c.close for c in candles]


def volumes_of(candles: Sequence[Candle]) -> list[float]:
    return [c.quote_volume for c in candles]


def snapshot_name(as_of_ms: int) -> str:
    moment = datetime.fromtimestamp(as_of_ms / 1000, tz=timezone.utc)
    return moment.strftime("%Y-%m-%dT%H%M%SZ")


def utc_iso(ts_ms: int | None = None) -> str:
    if ts_ms is None:
        return datetime.now(timezone.utc).isoformat(timespec="seconds")
    return datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc).isoformat(timespec="seconds")
