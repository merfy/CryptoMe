"""TSMOM Ensemble signal calculation and point-in-time portfolio backtest."""

from __future__ import annotations

import math
import random
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

from crypto_core.indicators import ema_series
from crypto_core.models import DAY_MS, Candle
from crypto_core.paths import MARKET_DATA_DIR
from crypto_core.portfolio import (
    align_trading_days,
    compute_equity_metrics,
    load_daily_panel,
    market_dir_fingerprint,
    point_in_time_universe,
)
from projects.tsmom_ensemble import config


@dataclass
class PreparedPanel:
    days: list[int]
    symbols: list[str]
    day_index: dict[int, int]
    opens: dict[str, list[float | None]]
    closes: dict[str, list[float | None]]
    scores: dict[str, list[float]]
    horizon_states: dict[str, list[tuple[bool, ...]]]
    ann_vols: dict[str, list[float]]
    universes: list[list[str]]


def prepare_panel(
    panel: Mapping[str, Sequence[Candle]],
    *,
    start_date: str | None = config.DEFAULT_START_DATE,
    end_date: str | None = None,
    top_n: int = config.UNIVERSE_TOP_N,
) -> PreparedPanel:
    days, by_symbol = align_trading_days(panel, start_date=None, end_date=end_date, min_active_symbols=10)
    if not days:
        return PreparedPanel([], [], {}, {}, {}, {}, {}, {}, [])

    day_index = {d: i for i, d in enumerate(days)}
    symbols = sorted(by_symbol)
    n_days = len(days)

    opens: dict[str, list[float | None]] = {}
    closes: dict[str, list[float | None]] = {}
    scores: dict[str, list[float]] = {}
    horizon_states: dict[str, list[tuple[bool, ...]]] = {}
    ann_vols: dict[str, list[float]] = {}
    history_counts: dict[str, dict[int, int]] = {}
    trailing_vols: dict[str, dict[int, float]] = {}

    for sym in symbols:
        candles = sorted(panel[sym], key=lambda c: c.open_time_ms)
        sym_closes = [c.close for c in candles]
        ema_pairs = [
            (ema_series(sym_closes, fast), ema_series(sym_closes, slow))
            for fast, slow in config.HORIZONS
        ]
        log_rets: list[float] = [0.0]
        for idx in range(1, len(sym_closes)):
            prev_c = sym_closes[idx - 1]
            cur_c = sym_closes[idx]
            log_rets.append(math.log(cur_c / prev_c) if prev_c > 0 and cur_c > 0 else 0.0)

        sym_open = [None] * n_days
        sym_close = [None] * n_days
        sym_score = [0.0] * n_days
        sym_hstate: list[tuple[bool, ...]] = [(False, False, False, False)] * n_days
        sym_vol = [1.0] * n_days
        h_counts: dict[int, int] = {}
        t_vols: dict[int, float] = {}

        vol_sum = 0.0
        vol_w = config.VOL_LOOKBACK_BARS
        ret_sum = 0.0
        ret_sq_sum = 0.0
        sqrt_365 = math.sqrt(365.0)
        for idx, c in enumerate(candles):
            if idx >= 1:
                r = log_rets[idx]
                ret_sum += r
                ret_sq_sum += r * r
                if idx > vol_w:
                    old = log_rets[idx - vol_w]
                    ret_sum -= old
                    ret_sq_sum -= old * old

            vol_sum += c.quote_volume
            if idx >= config.UNIVERSE_VOL_WINDOW:
                vol_sum -= candles[idx - config.UNIVERSE_VOL_WINDOW].quote_volume
            d_key = (c.open_time_ms // DAY_MS) * DAY_MS
            h_counts[d_key] = idx + 1
            win_len = min(idx + 1, config.UNIVERSE_VOL_WINDOW)
            t_vols[d_key] = vol_sum / win_len if win_len > 0 else 0.0

            d_i = day_index.get(d_key)
            if d_i is None:
                continue
            sym_open[d_i] = c.open
            sym_close[d_i] = c.close

            flags: list[bool] = []
            for fast_arr, slow_arr in ema_pairs:
                fv = fast_arr[idx]
                sv = slow_arr[idx]
                flags.append(bool(fv is not None and sv is not None and fv > sv))
            sym_hstate[d_i] = tuple(flags)
            sym_score[d_i] = sum(1.0 for f in flags if f) / len(config.HORIZONS)

            if idx >= vol_w and vol_w > 1:
                var = max(0.0, (ret_sq_sum - (ret_sum * ret_sum) / vol_w) / (vol_w - 1))
                ann_v = math.sqrt(var) * sqrt_365
                sym_vol[d_i] = max(config.VOL_FLOOR, ann_v)
            else:
                sym_vol[d_i] = 1.0

        opens[sym] = sym_open
        closes[sym] = sym_close
        scores[sym] = sym_score
        horizon_states[sym] = sym_hstate
        ann_vols[sym] = sym_vol
        history_counts[sym] = h_counts
        trailing_vols[sym] = t_vols

    start_ms = (
        int(datetime.strptime(start_date, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)
        if start_date
        else days[0]
    )
    eval_start_idx = next((i for i, d in enumerate(days) if d >= start_ms), 0)
    days = days[eval_start_idx:]
    day_index = {d: i for i, d in enumerate(days)}
    for sym in symbols:
        opens[sym] = opens[sym][eval_start_idx:]
        closes[sym] = closes[sym][eval_start_idx:]
        scores[sym] = scores[sym][eval_start_idx:]
        horizon_states[sym] = horizon_states[sym][eval_start_idx:]
        ann_vols[sym] = ann_vols[sym][eval_start_idx:]

    universes: list[list[str]] = []
    for d in days:
        universes.append(
            point_in_time_universe(
                by_symbol,
                d,
                top_n=top_n,
                vol_window=config.UNIVERSE_VOL_WINDOW,
                min_history=config.MIN_HISTORY_BARS,
                history_counts=history_counts,
                trailing_vols=trailing_vols,
            )
        )

    return PreparedPanel(
        days=days,
        symbols=symbols,
        day_index=day_index,
        opens=opens,
        closes=closes,
        scores=scores,
        horizon_states=horizon_states,
        ann_vols=ann_vols,
        universes=universes,
    )


def _target_weights(
    universe: Sequence[str],
    scores_at_t: Mapping[str, float],
    vols_at_t: Mapping[str, float],
    *,
    target_vol: float,
    max_weight: float = config.MAX_WEIGHT_PER_ASSET,
    gross_cap: float = config.GROSS_CAP,
) -> dict[str, float]:
    n = len(universe)
    if n == 0:
        return {}
    inv_sqrt_n = 1.0 / math.sqrt(n)
    raw: dict[str, float] = {}
    for sym in universe:
        sc = scores_at_t.get(sym, 0.0)
        if sc <= 0:
            continue
        vol = max(config.VOL_FLOOR, vols_at_t.get(sym, 1.0))
        w = min(max_weight, sc * (target_vol * inv_sqrt_n) / vol)
        if w > 0:
            raw[sym] = w
    total = sum(raw.values())
    if total > gross_cap and total > 0:
        scale = gross_cap / total
        raw = {sym: w * scale for sym, w in raw.items()}
    return raw


def simulate_prepared(
    prep: PreparedPanel,
    *,
    target_vol: float = config.DEFAULT_TARGET_VOL,
    score_overrides: Mapping[str, Sequence[float]] | None = None,
    one_way_cost: float = config.ONE_WAY_COST_RATE,
    initial_equity: float = 10_000.0,
) -> dict[str, Any]:
    n_days = len(prep.days)
    if n_days < 3:
        return {"equity_curve": [], "metrics": compute_equity_metrics([]).to_dict(), "avg_daily_turnover_pct": 0.0}

    score_src = score_overrides if score_overrides is not None else prep.scores
    equity = initial_equity
    equity_curve: list[tuple[int, float]] = [(prep.days[1], equity)]
    cur_weights: dict[str, float] = {}
    turnovers: list[float] = []
    invested_ratios: list[float] = []

    for t in range(n_days - 2):
        universe = prep.universes[t]
        scores_t = {sym: score_src[sym][t] for sym in universe}
        vols_t = {sym: prep.ann_vols[sym][t] for sym in universe}
        desired = _target_weights(universe, scores_t, vols_t, target_vol=target_vol)

        # Apply rebalance buffer (but always exit if desired == 0)
        next_weights: dict[str, float] = {}
        all_syms = set(cur_weights) | set(desired)
        turnover = 0.0
        for sym in all_syms:
            w_prev = cur_weights.get(sym, 0.0)
            w_des = desired.get(sym, 0.0)
            o_next = prep.opens[sym][t + 1]
            o_after = prep.opens[sym][t + 2]
            if o_next is None or o_next <= 0 or o_after is None or o_after <= 0:
                # Cannot hold across missing bar; force flat if possible
                w_target = 0.0
            elif w_des == 0.0:
                w_target = 0.0
            elif abs(w_des - w_prev) < config.REBALANCE_BUFFER:
                w_target = w_prev
            else:
                w_target = w_des

            turnover += abs(w_target - w_prev)
            if w_target > 0:
                next_weights[sym] = w_target

        cost = turnover * one_way_cost
        port_ret = 0.0
        drifted_weights: dict[str, float] = {}
        for sym, w in next_weights.items():
            o1 = prep.opens[sym][t + 1]
            o2 = prep.opens[sym][t + 2]
            if o1 and o2 and o1 > 0:
                r = o2 / o1 - 1.0
                port_ret += w * r
                drifted_weights[sym] = w * (1.0 + r)

        net_factor = max(0.0, 1.0 + port_ret - cost)
        equity *= net_factor
        if net_factor > 0:
            cur_weights = {sym: dw / net_factor for sym, dw in drifted_weights.items()}
        else:
            cur_weights = {}

        turnovers.append(turnover)
        invested_ratios.append(sum(next_weights.values()))
        equity_curve.append((prep.days[t + 2], equity))

    metrics = compute_equity_metrics(equity_curve)
    return {
        "equity_curve": equity_curve,
        "metrics": metrics.to_dict(),
        "avg_daily_turnover_pct": round((sum(turnovers) / max(1, len(turnovers))) * 100.0, 2),
        "avg_invested_pct": round((sum(invested_ratios) / max(1, len(invested_ratios))) * 100.0, 2),
    }


def _benchmark_curves(prep: PreparedPanel, initial_equity: float = 10_000.0) -> dict[str, Any]:
    n_days = len(prep.days)
    if n_days < 3:
        return {"btc": [], "ew": [], "btc_metrics": {}, "ew_metrics": {}}

    btc_eq = initial_equity
    ew_eq = initial_equity
    btc_curve: list[tuple[int, float]] = [(prep.days[1], btc_eq)]
    ew_curve: list[tuple[int, float]] = [(prep.days[1], ew_eq)]

    for t in range(n_days - 2):
        # BTC B&H
        if "BTCUSDT" in prep.opens:
            o1 = prep.opens["BTCUSDT"][t + 1]
            o2 = prep.opens["BTCUSDT"][t + 2]
            if o1 and o2 and o1 > 0:
                btc_eq *= o2 / o1
        btc_curve.append((prep.days[t + 2], btc_eq))

        # Dynamic Equal-Weight Universe B&H
        uni = prep.universes[t]
        rets = []
        for sym in uni:
            o1 = prep.opens[sym][t + 1]
            o2 = prep.opens[sym][t + 2]
            if o1 and o2 and o1 > 0:
                rets.append(o2 / o1 - 1.0)
        if rets:
            ew_eq *= 1.0 + sum(rets) / len(rets)
        ew_curve.append((prep.days[t + 2], ew_eq))

    return {
        "btc": [{"time": ts // 1000, "value": round(val, 2)} for ts, val in btc_curve],
        "ew": [{"time": ts // 1000, "value": round(val, 2)} for ts, val in ew_curve],
        "btc_metrics": compute_equity_metrics(btc_curve).to_dict(),
        "ew_metrics": compute_equity_metrics(ew_curve).to_dict(),
    }


_CACHE_LOCK = threading.Lock()
_PREPARED_CACHE: dict[tuple[Any, ...], PreparedPanel] = {}
_BACKTEST_CACHE: dict[tuple[Any, ...], dict[str, Any]] = {}
_MAX_CACHE_ENTRIES = 16


def _get_prepared_panel(
    market_data_dir: Path | None,
    *,
    start_date: str,
    top_n: int,
) -> tuple[tuple[Any, ...], PreparedPanel]:
    data_dir = Path(market_data_dir) if market_data_dir else MARKET_DATA_DIR
    fp = market_dir_fingerprint(data_dir, "1d")
    utc_day = int(time.time() // 86400)
    key = (fp, utc_day, start_date, top_n)
    with _CACHE_LOCK:
        cached = _PREPARED_CACHE.get(key)
        if cached is not None:
            return (fp, utc_day), cached
        panel = load_daily_panel(market_data_dir=data_dir, min_bars=config.MIN_HISTORY_BARS)
        prep = prepare_panel(panel, start_date=start_date, top_n=top_n)
        if len(_PREPARED_CACHE) >= _MAX_CACHE_ENTRIES:
            _PREPARED_CACHE.pop(next(iter(_PREPARED_CACHE)), None)
        _PREPARED_CACHE[key] = prep
        return (fp, utc_day), prep


def compute_current_signals(
    *,
    market_data_dir: Path | None = None,
    target_vol: float = config.DEFAULT_TARGET_VOL,
    top_n: int = config.UNIVERSE_TOP_N,
) -> dict[str, Any]:
    _, prep = _get_prepared_panel(
        market_data_dir,
        start_date=config.DEFAULT_START_DATE,
        top_n=top_n,
    )
    if not prep.days:
        return {"as_of_date": None, "positions": [], "total_weight_pct": 0.0}

    t = len(prep.days) - 1
    universe = prep.universes[t]
    scores_t = {sym: prep.scores[sym][t] for sym in universe}
    vols_t = {sym: prep.ann_vols[sym][t] for sym in universe}
    weights = _target_weights(universe, scores_t, vols_t, target_vol=target_vol)

    rows = []
    for sym in universe:
        h = prep.horizon_states[sym][t]
        rows.append(
            {
                "symbol": sym,
                "close": prep.closes[sym][t],
                "score": round(scores_t[sym], 2),
                "ann_vol_pct": round(vols_t[sym] * 100.0, 1),
                "target_weight_pct": round(weights.get(sym, 0.0) * 100.0, 2),
                "horizons": {
                    f"{f}/{s}": flag for (f, s), flag in zip(config.HORIZONS, h)
                },
            }
        )
    rows.sort(key=lambda r: (-r["target_weight_pct"], -r["score"], r["symbol"]))
    as_of = datetime.fromtimestamp(prep.days[t] / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
    return {
        "as_of_date": as_of,
        "universe_size": len(universe),
        "total_weight_pct": round(sum(weights.values()) * 100.0, 2),
        "cash_weight_pct": round(max(0.0, 1.0 - sum(weights.values())) * 100.0, 2),
        "positions": rows,
    }


def run_backtest(
    *,
    market_data_dir: Path | None = None,
    start_date: str = config.DEFAULT_START_DATE,
    target_vol: float = config.DEFAULT_TARGET_VOL,
    top_n: int = config.UNIVERSE_TOP_N,
) -> dict[str, Any]:
    data_dir = Path(market_data_dir) if market_data_dir else MARKET_DATA_DIR
    fp = market_dir_fingerprint(data_dir, "1d")
    utc_day = int(time.time() // 86400)
    bt_key = (fp, utc_day, start_date, round(target_vol, 6), top_n)
    with _CACHE_LOCK:
        cached = _BACKTEST_CACHE.get(bt_key)
        if cached is not None:
            return cached

    _, prep = _get_prepared_panel(data_dir, start_date=start_date, top_n=top_n)
    sim = simulate_prepared(prep, target_vol=target_vol)
    bench = _benchmark_curves(prep)
    curve_pts = [
        {"time": ts // 1000, "value": round(val, 2)} for ts, val in sim["equity_curve"]
    ]
    result = {
        "start_date": start_date,
        "target_vol": target_vol,
        "top_n": top_n,
        "metrics": sim["metrics"],
        "avg_daily_turnover_pct": sim["avg_daily_turnover_pct"],
        "avg_invested_pct": sim["avg_invested_pct"],
        "equity_curve": curve_pts,
        "benchmarks": bench,
    }
    with _CACHE_LOCK:
        if len(_BACKTEST_CACHE) >= _MAX_CACHE_ENTRIES:
            _BACKTEST_CACHE.pop(next(iter(_BACKTEST_CACHE)), None)
        _BACKTEST_CACHE[bt_key] = result
    return result


def shift_scores_for_permutation(
    prep: PreparedPanel,
    rng: random.Random,
) -> dict[str, list[float]]:
    n_days = len(prep.days)
    shifted: dict[str, list[float]] = {}
    low = min(30, max(1, n_days // 4))
    high = max(low + 1, n_days - low)
    for sym, arr in prep.scores.items():
        offset = rng.randint(low, high)
        shifted[sym] = arr[offset:] + arr[:offset]
    return shifted
