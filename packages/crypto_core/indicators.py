"""Shared pure indicator functions for momentum scanning and single-coin TA."""

from __future__ import annotations

from statistics import mean
from typing import Optional, Sequence

from crypto_core.models import Candle


class InsufficientHistory(ValueError):
    """Raised when candle history is too short for a requested indicator."""


def _rolling_max(values: Sequence[float], window: int) -> list[Optional[float]]:
    """``out[i] = max(values[i-window : i])`` (excludes ``values[i]``)."""
    out: list[Optional[float]] = [None] * len(values)
    queue: list[int] = []
    for index, value in enumerate(values):
        while queue and queue[0] < index - window:
            queue.pop(0)
        if queue and index >= window:
            out[index] = values[queue[0]]
        while queue and values[queue[-1]] <= value:
            queue.pop()
        queue.append(index)
    return out


def sma_series(values: Sequence[float], window: int) -> list[Optional[float]]:
    if window <= 0:
        raise ValueError("window must be positive")
    out: list[Optional[float]] = [None] * len(values)
    running = 0.0
    for index, value in enumerate(values):
        running += value
        if index >= window:
            running -= values[index - window]
        if index >= window - 1:
            out[index] = running / window
    return out


def sma(values: Sequence[float], window: int) -> float | None:
    return sma_series(values, window)[-1] if values else None


def ema_series(values: Sequence[float], window: int) -> list[Optional[float]]:
    """Exponential moving average seeded by the first `window` SMA."""
    if window <= 0:
        raise ValueError("window must be positive")
    out: list[Optional[float]] = [None] * len(values)
    if len(values) < window:
        return out
    seed = sum(values[:window]) / window
    out[window - 1] = seed
    alpha = 2.0 / (window + 1.0)
    prev = seed
    for index in range(window, len(values)):
        prev = values[index] * alpha + prev * (1.0 - alpha)
        out[index] = prev
    return out


def slope_pct_series(values: Sequence[Optional[float]], window: int) -> list[Optional[float]]:
    out: list[Optional[float]] = [None] * len(values)
    for index in range(window, len(values)):
        latest = values[index]
        earlier = values[index - window]
        if latest is None or earlier is None or earlier == 0:
            continue
        out[index] = (latest - earlier) / earlier * 100.0
    return out


def slope_pct(values: Sequence[Optional[float]], window: int) -> float | None:
    return slope_pct_series(values, window)[-1] if values else None


def true_range(candle: Candle, previous_close: float | None) -> float:
    if previous_close is None:
        return candle.high - candle.low
    return max(
        candle.high - candle.low,
        abs(candle.high - previous_close),
        abs(candle.low - previous_close),
    )


def atr_series(candles: Sequence[Candle], window: int = 20) -> list[Optional[float]]:
    """Wilder ATR series seeded by the first `window` true ranges."""
    if window <= 0:
        raise ValueError("window must be positive")
    out: list[Optional[float]] = [None] * len(candles)
    if len(candles) < window + 1:
        return out

    seed = 0.0
    for index in range(1, window + 1):
        seed += true_range(candles[index], candles[index - 1].close)
    previous = seed / window
    out[window] = previous
    for index in range(window + 1, len(candles)):
        value = true_range(candles[index], candles[index - 1].close)
        previous = (previous * (window - 1) + value) / window
        out[index] = previous
    return out


def atr(candles: Sequence[Candle], window: int = 20) -> float | None:
    return atr_series(candles, window)[-1] if len(candles) > window else None


def donchian_upper_series(candles: Sequence[Candle], window: int) -> list[Optional[float]]:
    """Donchian upper channel over prior `window` bars (excludes current bar)."""
    return _rolling_max([candle.high for candle in candles], window)


def donchian_upper(candles: Sequence[Candle], window: int) -> float | None:
    if len(candles) < window + 1:
        return None
    return max(candle.high for candle in candles[-window - 1 : -1])


def rolling_change_pct(closes: Sequence[float], window_hours: int = 24) -> float:
    if len(closes) < window_hours + 1:
        raise InsufficientHistory(
            f"need {window_hours + 1} closed candles, got {len(closes)}"
        )
    latest = closes[-1]
    reference = closes[-(window_hours + 1)]
    if reference <= 0:
        raise InsufficientHistory("reference close is not positive")
    return (latest / reference - 1.0) * 100.0


def rvol50(
    volumes: Sequence[float],
    basis: str = "day",
    window: int = 50,
    window_hours: int = 24,
) -> float:
    if basis == "hour":
        if len(volumes) < window + 1:
            raise InsufficientHistory(f"need {window + 1} closed candles for hourly RVOL")
        recent = volumes[-1]
        baseline = mean(volumes[-(window + 1) : -1])
        if baseline <= 0:
            raise InsufficientHistory("baseline volume is not positive")
        return recent / baseline

    if basis == "day":
        blocks_needed = window + 1
        if len(volumes) < blocks_needed * window_hours:
            raise InsufficientHistory(
                f"need {blocks_needed * window_hours} closed candles "
                f"for {window}d baseline, got {len(volumes)}"
            )
        blocks: list[float] = []
        end = len(volumes)
        for _ in range(blocks_needed):
            blocks.append(sum(volumes[end - window_hours : end]))
            end -= window_hours
        recent = blocks[0]
        baseline = mean(blocks[1:])
        if baseline <= 0:
            raise InsufficientHistory("baseline volume is not positive")
        return recent / baseline

    raise ValueError(f"unknown RVOL basis: {basis!r}")


def quote_volume_24h(volumes: Sequence[float], window_hours: int = 24) -> float:
    if len(volumes) < window_hours:
        raise InsufficientHistory(f"need {window_hours} closed candles")
    return sum(volumes[-window_hours:])


def relative_strength_pp(coin_change_pct: float, btc_change_pct: float) -> float:
    return coin_change_pct - btc_change_pct


def upper_shadow_ratio(candle: Candle) -> float:
    span = candle.high - candle.low
    if span <= 0:
        return 0.0
    body_top = max(candle.open, candle.close)
    return (candle.high - body_top) / span
