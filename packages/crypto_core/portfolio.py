"""Shared multi-asset portfolio loading, point-in-time universe, and performance metrics."""

from __future__ import annotations

import math
import os
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from statistics import fmean, stdev
from typing import Any, Mapping, Sequence

from crypto_core.market_data import (
    LEVERAGED_TOKEN_SUFFIXES,
    STABLE_BASE_ASSETS,
    list_cached_symbols,
    load_cache,
)
from crypto_core.models import DAY_MS, Candle, closed_candles
from crypto_core.paths import MARKET_DATA_DIR


@dataclass(frozen=True)
class PortfolioMetrics:
    days: int
    total_return_pct: float
    cagr_pct: float
    ann_vol_pct: float
    sharpe: float
    sortino: float
    calmar: float
    max_drawdown_pct: float
    win_rate_pct: float
    yearly_returns: dict[int, float]
    cagr_ex_best_year_pct: float

    def to_dict(self) -> dict:
        return {
            "days": self.days,
            "total_return_pct": round(self.total_return_pct, 2),
            "cagr_pct": round(self.cagr_pct, 2),
            "ann_vol_pct": round(self.ann_vol_pct, 2),
            "sharpe": round(self.sharpe, 3),
            "sortino": round(self.sortino, 3),
            "calmar": round(self.calmar, 3),
            "max_drawdown_pct": round(self.max_drawdown_pct, 2),
            "win_rate_pct": round(self.win_rate_pct, 2),
            "yearly_returns": {str(y): round(v, 2) for y, v in self.yearly_returns.items()},
            "cagr_ex_best_year_pct": round(self.cagr_ex_best_year_pct, 2),
        }


def is_excluded_symbol(symbol: str) -> bool:
    base = (symbol or "").upper()
    for quote in ("USDT", "USDC", "FDUSD", "BTC", "ETH", "BNB"):
        if base.endswith(quote) and len(base) > len(quote):
            base = base[: -len(quote)]
            break
    if base in STABLE_BASE_ASSETS:
        return True
    return base.endswith(LEVERAGED_TOKEN_SUFFIXES)


_PANEL_CACHE_LOCK = threading.Lock()
_PANEL_CACHE: dict[tuple[Any, ...], dict[str, list[Candle]]] = {}
_MAX_PANEL_CACHE_ENTRIES = 8


def market_dir_fingerprint(
    market_data_dir: Path | None = None,
    interval: str = "1d",
) -> tuple[str, int, int, int]:
    """Return a cheap directory fingerprint (path, count, max_mtime_ns, total_bytes)."""
    data_dir = Path(market_data_dir) if market_data_dir else MARKET_DATA_DIR
    target_dir = data_dir / "klines" / interval
    resolved = str(target_dir.resolve())
    if not target_dir.is_dir():
        return (resolved, 0, 0, 0)
    count = 0
    max_mtime_ns = 0
    total_size = 0
    try:
        with os.scandir(target_dir) as entries:
            for entry in entries:
                if not entry.name.endswith(".csv") or not entry.is_file():
                    continue
                st = entry.stat()
                count += 1
                if st.st_mtime_ns > max_mtime_ns:
                    max_mtime_ns = st.st_mtime_ns
                total_size += st.st_size
    except OSError:
        return (resolved, 0, 0, 0)
    return (resolved, count, max_mtime_ns, total_size)


def load_daily_panel(
    symbols: Sequence[str] | None = None,
    *,
    market_data_dir: Path | None = None,
    min_bars: int = 60,
    now_ms: int | None = None,
) -> dict[str, list[Candle]]:
    data_dir = Path(market_data_dir) if market_data_dir else MARKET_DATA_DIR
    cache_key: tuple[Any, ...] | None = None
    if symbols is None and now_ms is None:
        utc_day = int(time.time() // 86400)
        cache_key = (market_dir_fingerprint(data_dir, "1d"), min_bars, utc_day)
        with _PANEL_CACHE_LOCK:
            cached = _PANEL_CACHE.get(cache_key)
            if cached is not None:
                return cached

    def _build() -> dict[str, list[Candle]]:
        candidates = (
            [s.strip().upper() for s in symbols if s.strip()]
            if symbols is not None
            else list_cached_symbols("1d", data_dir)
        )
        panel: dict[str, list[Candle]] = {}
        for sym in candidates:
            if is_excluded_symbol(sym):
                continue
            raw = load_cache(data_dir / "klines" / "1d" / f"{sym}.csv")
            closed = closed_candles(raw, interval_ms=DAY_MS, now_ms=now_ms)
            if len(closed) >= min_bars:
                panel[sym] = closed
        return panel

    if cache_key is None:
        return _build()

    with _PANEL_CACHE_LOCK:
        cached = _PANEL_CACHE.get(cache_key)
        if cached is not None:
            return cached
        panel = _build()
        if len(_PANEL_CACHE) >= _MAX_PANEL_CACHE_ENTRIES:
            oldest_key = next(iter(_PANEL_CACHE))
            _PANEL_CACHE.pop(oldest_key, None)
        _PANEL_CACHE[cache_key] = panel
        return panel


def _parse_day_ms(date_str: str) -> int:
    dt = datetime.strptime(date_str.strip(), "%Y-%m-%d").replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1000)


def align_trading_days(
    panel: Mapping[str, Sequence[Candle]],
    *,
    start_date: str | None = None,
    end_date: str | None = None,
    min_active_symbols: int = 10,
) -> tuple[list[int], dict[str, dict[int, Candle]]]:
    """Align panel candles onto sorted UTC day timestamps."""
    day_counts: dict[int, int] = {}
    by_symbol: dict[str, dict[int, Candle]] = {}
    for sym, candles in panel.items():
        mapping: dict[int, Candle] = {}
        for c in candles:
            day_key = (c.open_time_ms // DAY_MS) * DAY_MS
            mapping[day_key] = c
            day_counts[day_key] = day_counts.get(day_key, 0) + 1
        by_symbol[sym] = mapping

    if not day_counts:
        return [], by_symbol

    start_ms = _parse_day_ms(start_date) if start_date else min(day_counts)
    if end_date:
        end_ms = _parse_day_ms(end_date)
    else:
        threshold = min(min_active_symbols, max(1, len(panel)))
        eligible = [ts for ts, cnt in day_counts.items() if cnt >= threshold]
        end_ms = max(eligible) if eligible else max(day_counts)

    days = sorted(ts for ts in day_counts if start_ms <= ts <= end_ms)
    return days, by_symbol


def point_in_time_universe(
    by_symbol: Mapping[str, Mapping[int, Candle]],
    day_ms: int,
    *,
    top_n: int,
    vol_window: int = 30,
    min_history: int = 60,
    history_counts: Mapping[str, Mapping[int, int]] | None = None,
    trailing_vols: Mapping[str, Mapping[int, float]] | None = None,
) -> list[str]:
    """Select top_n symbols strictly using data up to `day_ms`."""
    ranked: list[tuple[float, str]] = []
    for sym, series in by_symbol.items():
        if day_ms not in series:
            continue
        if history_counts is not None:
            hist = history_counts.get(sym, {}).get(day_ms, 0)
            if hist < min_history:
                continue
        else:
            hist_candles = [c for ts, c in series.items() if ts <= day_ms]
            if len(hist_candles) < min_history:
                continue

        if trailing_vols is not None:
            avg_vol = trailing_vols.get(sym, {}).get(day_ms, 0.0)
        else:
            win_start = day_ms - (vol_window - 1) * DAY_MS
            vols = [c.quote_volume for ts, c in series.items() if win_start <= ts <= day_ms]
            avg_vol = fmean(vols) if vols else 0.0

        if avg_vol > 0:
            ranked.append((avg_vol, sym))

    ranked.sort(key=lambda item: (-item[0], item[1]))
    return [sym for _, sym in ranked[:top_n]]


def compute_equity_metrics(
    equity_curve: Sequence[tuple[int, float]],
    *,
    annual_factor: float = 365.0,
) -> PortfolioMetrics:
    if len(equity_curve) < 2:
        return PortfolioMetrics(0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, {}, 0.0)

    start_eq = equity_curve[0][1]
    end_eq = equity_curve[-1][1]
    total_ret = (end_eq / start_eq - 1.0) * 100.0 if start_eq > 0 else 0.0

    daily_rets: list[float] = []
    peak = start_eq
    max_dd = 0.0
    year_bounds: dict[int, list[float]] = {}

    for i, (ts, eq) in enumerate(equity_curve):
        year = datetime.fromtimestamp(ts / 1000, tz=timezone.utc).year
        year_bounds.setdefault(year, []).append(eq)
        if eq > peak:
            peak = eq
        if peak > 0:
            max_dd = max(max_dd, (peak - eq) / peak * 100.0)
        if i > 0 and equity_curve[i - 1][1] > 0:
            daily_rets.append(eq / equity_curve[i - 1][1] - 1.0)

    days = len(daily_rets)
    years = max(days / annual_factor, 1e-6)
    cagr = ((end_eq / start_eq) ** (1.0 / years) - 1.0) * 100.0 if start_eq > 0 and end_eq > 0 else -100.0

    vol = stdev(daily_rets) * math.sqrt(annual_factor) if len(daily_rets) >= 2 else 0.0
    mean_ret = fmean(daily_rets) if daily_rets else 0.0
    sharpe = (mean_ret * annual_factor) / vol if vol > 1e-12 else 0.0

    downside = [min(0.0, r) for r in daily_rets]
    down_dev = math.sqrt(fmean(r * r for r in downside)) * math.sqrt(annual_factor) if downside else 0.0
    sortino = (mean_ret * annual_factor) / down_dev if down_dev > 1e-12 else 0.0
    calmar = cagr / max_dd if max_dd > 1e-9 else 0.0

    non_zero = [r for r in daily_rets if abs(r) > 1e-12]
    win_rate = (sum(1 for r in non_zero if r > 0) / len(non_zero) * 100.0) if non_zero else 0.0

    yearly_returns: dict[int, float] = {}
    sorted_years = sorted(year_bounds)
    prev_end = start_eq
    for yr in sorted_years:
        yr_end = year_bounds[yr][-1]
        yearly_returns[yr] = (yr_end / prev_end - 1.0) * 100.0 if prev_end > 0 else 0.0
        prev_end = yr_end

    if len(yearly_returns) >= 2:
        best_yr = max(yearly_returns, key=lambda y: yearly_returns[y])
        other_factors = [
            1.0 + ret / 100.0 for yr, ret in yearly_returns.items() if yr != best_yr
        ]
        comp = 1.0
        for f in other_factors:
            comp *= max(f, 1e-6)
        ex_days = sum(len(year_bounds[yr]) for yr in yearly_returns if yr != best_yr)
        ex_years = max(ex_days / annual_factor, 1e-6)
        cagr_ex_best = (comp ** (1.0 / ex_years) - 1.0) * 100.0
    else:
        cagr_ex_best = cagr

    return PortfolioMetrics(
        days=days,
        total_return_pct=total_ret,
        cagr_pct=cagr,
        ann_vol_pct=vol * 100.0,
        sharpe=sharpe,
        sortino=sortino,
        calmar=calmar,
        max_drawdown_pct=max_dd,
        win_rate_pct=win_rate,
        yearly_returns=yearly_returns,
        cagr_ex_best_year_pct=cagr_ex_best,
    )


def split_chronological_folds(
    equity_curve: Sequence[tuple[int, float]],
    n_folds: int = 5,
    *,
    annual_factor: float = 365.0,
) -> list[dict]:
    if len(equity_curve) < n_folds + 1:
        return []
    n = len(equity_curve)
    step = n // n_folds
    folds: list[dict] = []
    for k in range(n_folds):
        start_idx = k * step
        end_idx = n if k == n_folds - 1 else (k + 1) * step
        seg = equity_curve[start_idx:end_idx]
        if len(seg) < 2:
            continue
        m = compute_equity_metrics(seg, annual_factor=annual_factor)
        folds.append(
            {
                "fold": k + 1,
                "start": datetime.fromtimestamp(seg[0][0] / 1000, tz=timezone.utc).strftime("%Y-%m-%d"),
                "end": datetime.fromtimestamp(seg[-1][0] / 1000, tz=timezone.utc).strftime("%Y-%m-%d"),
                "return_pct": round(m.total_return_pct, 2),
                "sharpe": round(m.sharpe, 3),
                "max_drawdown_pct": round(m.max_drawdown_pct, 2),
            }
        )
    return folds
