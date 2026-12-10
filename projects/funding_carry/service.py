"""Funding rate carry simulation, opportunity scanner, and crowding monitor."""

from __future__ import annotations

import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from crypto_core.models import DAY_MS
from crypto_core.portfolio import compute_equity_metrics
from projects.funding_carry import config
from projects.funding_carry.client import FundingClient, FundingRecord

HOURS_PER_YEAR = 365.0 * 24.0
_PREMIUM_TTL_SECONDS = 90.0
_PREMIUM_STALE_MAX = 900.0
_CACHE_LOCK = threading.Lock()
_PREMIUM_CACHE: tuple[float, dict[str, dict[str, Any]]] | None = None
_PREMIUM_REFRESHING = False
_BASE_OPPS_CACHE: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
_BACKTEST_CACHE: dict[tuple[Any, ...], dict[str, Any]] = {}
_MAX_BACKTEST_CACHE_ENTRIES = 16


def _funding_dir_fingerprint(funding_dir: Path | None) -> tuple[str, int, int, int]:
    target = Path(funding_dir) if funding_dir else config.FUNDING_DATA_DIR
    resolved = str(target.resolve())
    if not target.is_dir():
        return (resolved, 0, 0, 0)
    count = 0
    max_mtime_ns = 0
    total_size = 0
    try:
        with os.scandir(target) as entries:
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


def _trailing_ann_pct(records: Sequence[FundingRecord], end_ms: int, window_days: int) -> float | None:
    start_ms = end_ms - window_days * DAY_MS
    window = [r for r in records if start_ms < r.funding_time_ms <= end_ms]
    if not window:
        return None
    total_rate = sum(r.funding_rate for r in window)
    # Normalize by exact span (defaulting to window_days if sparse)
    return (total_rate / window_days) * 365.0 * 100.0


def _crowding_level(ann_pct: float | None) -> str:
    if ann_pct is None:
        return "未知"
    if ann_pct >= config.CROWDING_HIGH_ANN_PCT:
        return "多头极度拥挤"
    if ann_pct <= config.CROWDING_LOW_ANN_PCT:
        return "空头极度拥挤"
    if ann_pct >= config.ENTER_ANN_7D_PCT:
        return "偏多正费率"
    return "中性"


def _signal_action(ann_7d: float | None, ann_3d: float | None) -> str:
    if ann_7d is None or ann_3d is None:
        return "无数据"
    if ann_7d >= config.ENTER_ANN_7D_PCT and ann_3d >= config.ENTER_ANN_3D_PCT:
        return "建仓"
    if ann_7d < config.EXIT_ANN_7D_PCT or ann_3d < config.EXIT_ANN_3D_PCT:
        return "平仓/观望"
    return "持有"


def warm_premium_cache(*, funding_dir: Path | None = None) -> int:
    """Synchronously refresh _PREMIUM_CACHE; intended for background scheduler."""
    client = FundingClient(funding_dir=funding_dir)
    fetched = client.premium_index()
    if fetched:
        with _CACHE_LOCK:
            globals()["_PREMIUM_CACHE"] = (time.monotonic(), fetched)
    return len(fetched)


def _trigger_bg_premium_refresh(funding_dir: Path | None = None) -> None:
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return
    with _CACHE_LOCK:
        if _PREMIUM_REFRESHING:
            return
        globals()["_PREMIUM_REFRESHING"] = True

    def _worker() -> None:
        try:
            warm_premium_cache(funding_dir=funding_dir)
        except Exception:
            pass
        finally:
            with _CACHE_LOCK:
                globals()["_PREMIUM_REFRESHING"] = False

    threading.Thread(target=_worker, name="cryptome-fc-prem-swr", daemon=True).start()


def compute_opportunities(
    *,
    funding_dir: Path | None = None,
    symbols: Sequence[str] = config.DEFAULT_SYMBOLS,
    allow_live_premium: bool = False,
    allow_blocking_live: bool = False,
) -> dict[str, Any]:
    client = FundingClient(funding_dir=funding_dir)
    live_map: dict[str, dict[str, Any]] = {}
    if allow_live_premium:
        now_mono = time.monotonic()
        with _CACHE_LOCK:
            cached = _PREMIUM_CACHE
        if cached is not None:
            age = now_mono - cached[0]
            if age < _PREMIUM_TTL_SECONDS:
                live_map = cached[1]
            elif age < _PREMIUM_STALE_MAX:
                live_map = cached[1]
                _trigger_bg_premium_refresh(funding_dir)
        if not live_map:
            if allow_blocking_live:
                try:
                    fetched = client.premium_index()
                    if fetched:
                        live_map = fetched
                        with _CACHE_LOCK:
                            globals()["_PREMIUM_CACHE"] = (now_mono, fetched)
                except Exception:
                    live_map = {}
            else:
                _trigger_bg_premium_refresh(funding_dir)

    fp = _funding_dir_fingerprint(funding_dir)
    base_key = (fp, tuple(symbols))
    with _CACHE_LOCK:
        cached_base = _BASE_OPPS_CACHE.get(base_key)

    if cached_base is None:
        base_rows: list[dict[str, Any]] = []
        for sym in symbols:
            recs = client.load(sym)
            if not recs:
                continue
            latest = recs[-1]
            end_ms = latest.funding_time_ms
            ann_3d = _trailing_ann_pct(recs, end_ms, 3)
            ann_7d = _trailing_ann_pct(recs, end_ms, 7)
            ann_30d = _trailing_ann_pct(recs, end_ms, 30)
            dt_hours = 8.0
            if len(recs) >= 2:
                diff_h = (recs[-1].funding_time_ms - recs[-2].funding_time_ms) / 3_600_000.0
                if 1.0 <= diff_h <= 24.0:
                    dt_hours = diff_h
            base_rows.append(
                {
                    "symbol": sym,
                    "records_count": len(recs),
                    "as_of_utc": datetime.fromtimestamp(end_ms / 1000, tz=timezone.utc).isoformat(timespec="seconds"),
                    "latest_rate": latest.funding_rate,
                    "dt_hours": dt_hours,
                    "ann_3d_pct": round(ann_3d, 2) if ann_3d is not None else None,
                    "ann_7d_pct": round(ann_7d, 2) if ann_7d is not None else None,
                    "ann_30d_pct": round(ann_30d, 2) if ann_30d is not None else None,
                    "mark_price": latest.mark_price,
                    "signal": _signal_action(ann_7d, ann_3d),
                }
            )
        with _CACHE_LOCK:
            if len(_BASE_OPPS_CACHE) >= 8:
                _BASE_OPPS_CACHE.clear()
            _BASE_OPPS_CACHE[base_key] = base_rows
        cached_base = base_rows

    rows: list[dict[str, Any]] = []
    for base in cached_base:
        sym = base["symbol"]
        live = live_map.get(sym)
        live_rate = live["last_funding_rate"] if live else base["latest_rate"]
        latest_ann = live_rate * (HOURS_PER_YEAR / base["dt_hours"]) * 100.0
        rows.append(
            {
                "symbol": sym,
                "records_count": base["records_count"],
                "as_of_utc": base["as_of_utc"],
                "latest_rate_bps": round(live_rate * 10_000.0, 3),
                "latest_ann_pct": round(latest_ann, 2),
                "ann_3d_pct": base["ann_3d_pct"],
                "ann_7d_pct": base["ann_7d_pct"],
                "ann_30d_pct": base["ann_30d_pct"],
                "basis_bps": live["basis_bps"] if live else None,
                "mark_price": live["mark_price"] if live else base["mark_price"],
                "signal": base["signal"],
                "crowding": _crowding_level(latest_ann),
            }
        )

    rows.sort(
        key=lambda r: (
            0 if r["signal"] == "建仓" else (1 if r["signal"] == "持有" else 2),
            -(r["ann_7d_pct"] if r["ann_7d_pct"] is not None else -999.0),
        )
    )
    return {
        "symbols_count": len(rows),
        "live_premium": bool(live_map),
        "opportunities": rows,
    }


def run_backtest(
    *,
    funding_dir: Path | None = None,
    symbols: Sequence[str] = config.DEFAULT_SYMBOLS,
    start_date: str = "2020-01-01",
    max_positions: int = config.MAX_POSITIONS,
    enter_ann_7d: float = config.ENTER_ANN_7D_PCT,
    exit_ann_7d: float = config.EXIT_ANN_7D_PCT,
    initial_equity: float = 10_000.0,
) -> dict[str, Any]:
    fp = _funding_dir_fingerprint(funding_dir)
    bt_key = (
        fp,
        tuple(symbols),
        start_date,
        max_positions,
        enter_ann_7d,
        exit_ann_7d,
        initial_equity,
    )
    with _CACHE_LOCK:
        cached = _BACKTEST_CACHE.get(bt_key)
        if cached is not None:
            return cached

    client = FundingClient(funding_dir=funding_dir)
    records_by_sym: dict[str, list[FundingRecord]] = {}
    all_times: set[int] = set()
    for sym in symbols:
        recs = client.load(sym)
        if recs:
            records_by_sym[sym] = recs
            for r in recs:
                all_times.add(r.funding_time_ms)

    if not records_by_sym:
        return {
            "start_date": start_date,
            "metrics": compute_equity_metrics([]).to_dict(),
            "benchmark_metrics": compute_equity_metrics([]).to_dict(),
            "equity_curve": [],
            "benchmark_curve": [],
            "trades_count": 0,
            "avg_positions": 0.0,
            "raw_curve": [],
        }

    start_ms = int(datetime.strptime(start_date, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)
    min_day = (max(start_ms, min(all_times)) // DAY_MS) * DAY_MS
    max_day = (max(all_times) // DAY_MS) * DAY_MS
    days = list(range(min_day, max_day + DAY_MS, DAY_MS))

    # Bucket funding settlements into UTC days (day_ms -> sum of funding_rate on that day)
    daily_funding: dict[str, dict[int, float]] = {}
    first_day: dict[str, int] = {}
    last_day: dict[str, int] = {}
    for sym, recs in records_by_sym.items():
        buckets: dict[int, float] = {}
        for r in recs:
            d = (r.funding_time_ms // DAY_MS) * DAY_MS
            buckets[d] = buckets.get(d, 0.0) + r.funding_rate
        daily_funding[sym] = buckets
        first_day[sym] = min(buckets)
        last_day[sym] = max(buckets)

    # Precompute trailing 3d and 7d annualized rates strictly up to day `d` (causal)
    ann_3d_map: dict[str, dict[int, float]] = {}
    ann_7d_map: dict[str, dict[int, float]] = {}
    for sym, buckets in daily_funding.items():
        m3: dict[int, float] = {}
        m7: dict[int, float] = {}
        sym_days = [d for d in days if first_day[sym] <= d <= last_day[sym]]
        vals = [buckets.get(d, 0.0) for d in sym_days]
        for idx, d in enumerate(sym_days):
            if idx >= 6:
                m3[d] = (sum(vals[idx - 2 : idx + 1]) / 3.0) * 365.0 * 100.0
                m7[d] = (sum(vals[idx - 6 : idx + 1]) / 7.0) * 365.0 * 100.0
        ann_3d_map[sym] = m3
        ann_7d_map[sym] = m7

    equity = initial_equity
    bench_eq = initial_equity
    raw_curve: list[tuple[int, float]] = [(days[0], equity)]
    bench_curve: list[tuple[int, float]] = [(days[0], bench_eq)]

    active: set[str] = set()
    trades_count = 0
    pos_counts: list[int] = []
    slot_weight = 1.0 / max_positions
    one_way_cost_on_slot = config.ONE_WAY_LEG_COST_ON_NOTIONAL * config.SLOT_SPOT_FRACTION

    for i in range(len(days) - 1):
        d = days[i]
        d_next = days[i + 1]

        # Decisions made at end of day `d`, applied to day `d_next` settlements
        to_exit = {
            sym
            for sym in active
            if ann_7d_map[sym].get(d, -999.0) < exit_ann_7d
            or ann_3d_map[sym].get(d, -999.0) < config.EXIT_ANN_3D_PCT
            or d_next > last_day[sym]
        }
        closed_count = len(to_exit)
        active -= to_exit

        candidates: list[tuple[float, str]] = []
        for sym in records_by_sym:
            if sym in active or d_next < first_day[sym] or d_next > last_day[sym]:
                continue
            a7 = ann_7d_map[sym].get(d)
            a3 = ann_3d_map[sym].get(d)
            if a7 is not None and a3 is not None and a7 >= enter_ann_7d and a3 >= config.ENTER_ANN_3D_PCT:
                candidates.append((a7, sym))
        candidates.sort(key=lambda x: (-x[0], x[1]))

        slots_free = max_positions - len(active)
        entered_count = 0
        for _, sym in candidates[:slots_free]:
            active.add(sym)
            entered_count += 1
            trades_count += 1

        cost = (closed_count + entered_count) * slot_weight * one_way_cost_on_slot
        carry_ret = sum(
            slot_weight * config.SLOT_SPOT_FRACTION * daily_funding[sym].get(d_next, 0.0)
            for sym in active
        )
        equity *= max(0.0, 1.0 + carry_ret - cost)
        raw_curve.append((d_next, equity))
        pos_counts.append(len(active))

        # Benchmark: always-on equal-weight across all live symbols
        live_syms = [s for s in records_by_sym if first_day[s] <= d_next <= last_day[s]]
        if live_syms:
            ew_ret = sum(
                config.SLOT_SPOT_FRACTION * daily_funding[s].get(d_next, 0.0)
                for s in live_syms
            ) / len(live_syms)
            bench_eq *= max(0.0, 1.0 + ew_ret)
        bench_curve.append((d_next, bench_eq))

    metrics = compute_equity_metrics(raw_curve)
    bench_metrics = compute_equity_metrics(bench_curve)
    result = {
        "start_date": start_date,
        "metrics": metrics.to_dict(),
        "benchmark_metrics": bench_metrics.to_dict(),
        "equity_curve": [{"time": ts // 1000, "value": round(val, 2)} for ts, val in raw_curve],
        "benchmark_curve": [{"time": ts // 1000, "value": round(val, 2)} for ts, val in bench_curve],
        "trades_count": trades_count,
        "avg_positions": round(sum(pos_counts) / max(1, len(pos_counts)), 2),
        "raw_curve": raw_curve,
    }
    with _CACHE_LOCK:
        if len(_BACKTEST_CACHE) >= _MAX_BACKTEST_CACHE_ENTRIES:
            _BACKTEST_CACHE.pop(next(iter(_BACKTEST_CACHE)), None)
        _BACKTEST_CACHE[bt_key] = result
    return result
