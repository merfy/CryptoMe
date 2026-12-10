"""Cross-sectional momentum ranking and weekly rotation backtest."""

from __future__ import annotations

import math
import random
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from statistics import fmean
from typing import Any, Mapping, Sequence

from crypto_core.indicators import sma_series
from crypto_core.models import DAY_MS, Candle
from crypto_core.paths import MARKET_DATA_DIR
from crypto_core.portfolio import (
    align_trading_days,
    compute_equity_metrics,
    load_daily_panel,
    market_dir_fingerprint,
    point_in_time_universe,
)
from projects.xs_momentum import config


@dataclass
class PreparedXsPanel:
    days: list[int]
    symbols: list[str]
    opens: dict[str, list[float | None]]
    closes: dict[str, list[float | None]]
    ret_7d: dict[str, list[float | None]]
    ret_14d: dict[str, list[float | None]]
    ret_30d: dict[str, list[float | None]]
    daily_vol: dict[str, list[float]]
    scores: dict[str, list[float | None]]
    btc_throttle: list[float]
    btc_regime_label: list[str]
    universes: list[list[str]]


def prepare_xs_panel(
    panel: Mapping[str, Sequence[Candle]],
    *,
    start_date: str | None = config.DEFAULT_START_DATE,
    end_date: str | None = None,
    top_n: int = config.UNIVERSE_TOP_N,
) -> PreparedXsPanel:
    days, by_symbol = align_trading_days(panel, start_date=None, end_date=end_date, min_active_symbols=10)
    if not days:
        return PreparedXsPanel([], [], {}, {}, {}, {}, {}, {}, {}, [], [], [])

    day_index = {d: i for i, d in enumerate(days)}
    symbols = sorted(by_symbol)
    n_days = len(days)

    opens: dict[str, list[float | None]] = {}
    closes: dict[str, list[float | None]] = {}
    ret_7d: dict[str, list[float | None]] = {}
    ret_14d: dict[str, list[float | None]] = {}
    ret_30d: dict[str, list[float | None]] = {}
    daily_vol: dict[str, list[float]] = {}
    scores: dict[str, list[float | None]] = {}
    history_counts: dict[str, dict[int, int]] = {}
    trailing_vols: dict[str, dict[int, float]] = {}

    btc_throttle = [1.0] * n_days
    btc_regime_label = ["进攻 (100%)"] * n_days

    for sym in symbols:
        candles = sorted(panel[sym], key=lambda c: c.open_time_ms)
        sym_closes = [c.close for c in candles]
        rets = [0.0]
        for idx in range(1, len(sym_closes)):
            prev_c = sym_closes[idx - 1]
            cur_c = sym_closes[idx]
            rets.append((cur_c / prev_c - 1.0) if prev_c > 0 else 0.0)

        btc_sma50 = sma_series(sym_closes, config.BTC_SMA_FAST) if sym == config.BTC_SYMBOL else None
        btc_sma200 = sma_series(sym_closes, config.BTC_SMA_SLOW) if sym == config.BTC_SYMBOL else None

        sym_open: list[float | None] = [None] * n_days
        sym_close: list[float | None] = [None] * n_days
        sym_r7: list[float | None] = [None] * n_days
        sym_r14: list[float | None] = [None] * n_days
        sym_r30: list[float | None] = [None] * n_days
        sym_vol: list[float] = [0.05] * n_days
        sym_score: list[float | None] = [None] * n_days
        h_counts: dict[int, int] = {}
        t_vols: dict[int, float] = {}

        vol_sum = 0.0
        vol_w = config.VOL_LOOKBACK_BARS
        ret_sum = 0.0
        ret_sq_sum = 0.0
        for idx, c in enumerate(candles):
            if idx >= 1:
                r = rets[idx]
                ret_sum += r
                ret_sq_sum += r * r
                if idx > vol_w:
                    old = rets[idx - vol_w]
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

            if btc_sma50 is not None and btc_sma200 is not None:
                s50 = btc_sma50[idx]
                s200 = btc_sma200[idx]
                if s50 is not None and c.close >= s50:
                    btc_throttle[d_i] = 1.0
                    btc_regime_label[d_i] = "进攻 (100%)"
                elif s200 is not None and c.close >= s200:
                    btc_throttle[d_i] = 0.5
                    btc_regime_label[d_i] = "防御 (50%)"
                elif s50 is not None and s200 is not None:
                    btc_throttle[d_i] = 0.0
                    btc_regime_label[d_i] = "熊市空仓 (0%)"

            if idx >= vol_w and vol_w > 1:
                var = max(0.0, (ret_sq_sum - (ret_sum * ret_sum) / vol_w) / (vol_w - 1))
                vol_val = max(config.VOL_FLOOR, math.sqrt(var))
            else:
                vol_val = 0.05
            sym_vol[d_i] = vol_val

            if idx >= 30:
                r7 = c.close / sym_closes[idx - 7] - 1.0 if sym_closes[idx - 7] > 0 else 0.0
                r14 = c.close / sym_closes[idx - 14] - 1.0 if sym_closes[idx - 14] > 0 else 0.0
                r30 = c.close / sym_closes[idx - 30] - 1.0 if sym_closes[idx - 30] > 0 else 0.0
                sym_r7[d_i] = r7
                sym_r14[d_i] = r14
                sym_r30[d_i] = r30
                sym_score[d_i] = ((r7 / vol_val) + (r14 / vol_val) + (r30 / vol_val)) / 3.0

        opens[sym] = sym_open
        closes[sym] = sym_close
        ret_7d[sym] = sym_r7
        ret_14d[sym] = sym_r14
        ret_30d[sym] = sym_r30
        daily_vol[sym] = sym_vol
        scores[sym] = sym_score
        history_counts[sym] = h_counts
        trailing_vols[sym] = t_vols

    start_ms = (
        int(datetime.strptime(start_date, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)
        if start_date
        else days[0]
    )
    eval_idx = next((i for i, d in enumerate(days) if d >= start_ms), 0)
    days = days[eval_idx:]
    btc_throttle = btc_throttle[eval_idx:]
    btc_regime_label = btc_regime_label[eval_idx:]
    for sym in symbols:
        opens[sym] = opens[sym][eval_idx:]
        closes[sym] = closes[sym][eval_idx:]
        ret_7d[sym] = ret_7d[sym][eval_idx:]
        ret_14d[sym] = ret_14d[sym][eval_idx:]
        ret_30d[sym] = ret_30d[sym][eval_idx:]
        daily_vol[sym] = daily_vol[sym][eval_idx:]
        scores[sym] = scores[sym][eval_idx:]

    universes = [
        point_in_time_universe(
            by_symbol,
            d,
            top_n=top_n,
            vol_window=config.UNIVERSE_VOL_WINDOW,
            min_history=config.MIN_HISTORY_BARS,
            history_counts=history_counts,
            trailing_vols=trailing_vols,
        )
        for d in days
    ]

    return PreparedXsPanel(
        days=days,
        symbols=symbols,
        opens=opens,
        closes=closes,
        ret_7d=ret_7d,
        ret_14d=ret_14d,
        ret_30d=ret_30d,
        daily_vol=daily_vol,
        scores=scores,
        btc_throttle=btc_throttle,
        btc_regime_label=btc_regime_label,
        universes=universes,
    )


def _select_weights(
    prep: PreparedXsPanel,
    t: int,
    *,
    top_k: int = config.TOP_K,
    rng: random.Random | None = None,
) -> dict[str, float]:
    cap = prep.btc_throttle[t]
    if cap <= 0.0:
        return {}
    universe = prep.universes[t]
    if not universe:
        return {}

    if rng is not None:
        picked = rng.sample(universe, min(top_k, len(universe)))
    else:
        eligible: list[tuple[float, str]] = []
        for sym in universe:
            sc = prep.scores[sym][t]
            r14 = prep.ret_14d[sym][t]
            if sc is None or r14 is None:
                continue
            if sc > 0.0 and r14 > 0.0:
                eligible.append((sc, sym))
        eligible.sort(key=lambda item: (-item[0], item[1]))
        picked = [sym for _, sym in eligible[:top_k]]

    if not picked:
        return {}

    inv_vols = {sym: 1.0 / max(config.VOL_FLOOR, prep.daily_vol[sym][t]) for sym in picked}
    sum_inv = sum(inv_vols.values())
    if sum_inv <= 0:
        return {}

    weights = {
        sym: min(config.MAX_WEIGHT_PER_ASSET, cap * (iv / sum_inv))
        for sym, iv in inv_vols.items()
    }
    return weights


def simulate_xs(
    prep: PreparedXsPanel,
    *,
    rebalance_days: int = config.REBALANCE_DAYS,
    top_k: int = config.TOP_K,
    one_way_cost: float = config.ONE_WAY_COST_RATE,
    initial_equity: float = 10_000.0,
    rng: random.Random | None = None,
) -> dict[str, Any]:
    n_days = len(prep.days)
    if n_days < 3:
        return {"equity_curve": [], "metrics": compute_equity_metrics([]).to_dict(), "avg_weekly_turnover_pct": 0.0}

    equity = initial_equity
    equity_curve: list[tuple[int, float]] = [(prep.days[1], equity)]
    cur_weights: dict[str, float] = {}
    rebalance_turnovers: list[float] = []
    invested_ratios: list[float] = []

    for t in range(n_days - 2):
        is_rebalance = (t % rebalance_days == 0)
        turnover = 0.0

        if is_rebalance:
            desired = _select_weights(prep, t, top_k=top_k, rng=rng)
            next_weights: dict[str, float] = {}
            for sym in set(cur_weights) | set(desired):
                w_prev = cur_weights.get(sym, 0.0)
                w_des = desired.get(sym, 0.0)
                o1 = prep.opens[sym][t + 1]
                o2 = prep.opens[sym][t + 2]
                if not o1 or o1 <= 0 or not o2 or o2 <= 0:
                    w_des = 0.0
                turnover += abs(w_des - w_prev)
                if w_des > 0:
                    next_weights[sym] = w_des
            rebalance_turnovers.append(turnover)
        else:
            next_weights = {}
            for sym, w_prev in cur_weights.items():
                o1 = prep.opens[sym][t + 1]
                o2 = prep.opens[sym][t + 2]
                if o1 and o1 > 0 and o2 and o2 > 0:
                    next_weights[sym] = w_prev
                else:
                    turnover += w_prev

        cost = turnover * one_way_cost
        port_ret = 0.0
        drifted: dict[str, float] = {}
        for sym, w in next_weights.items():
            o1 = prep.opens[sym][t + 1]
            o2 = prep.opens[sym][t + 2]
            if o1 and o2 and o1 > 0:
                r = o2 / o1 - 1.0
                port_ret += w * r
                drifted[sym] = w * (1.0 + r)

        net_factor = max(0.0, 1.0 + port_ret - cost)
        equity *= net_factor
        cur_weights = {sym: dw / net_factor for sym, dw in drifted.items()} if net_factor > 0 else {}
        invested_ratios.append(sum(next_weights.values()))
        equity_curve.append((prep.days[t + 2], equity))

    metrics = compute_equity_metrics(equity_curve)
    return {
        "equity_curve": equity_curve,
        "metrics": metrics.to_dict(),
        "avg_weekly_turnover_pct": round(fmean(rebalance_turnovers) * 100.0, 2) if rebalance_turnovers else 0.0,
        "avg_invested_pct": round(fmean(invested_ratios) * 100.0, 2) if invested_ratios else 0.0,
    }


def _benchmark_curves(prep: PreparedXsPanel, initial_equity: float = 10_000.0) -> dict[str, Any]:
    n_days = len(prep.days)
    if n_days < 3:
        return {"btc": [], "ew": [], "btc_metrics": {}, "ew_metrics": {}}
    btc_eq = initial_equity
    ew_eq = initial_equity
    btc_curve: list[tuple[int, float]] = [(prep.days[1], btc_eq)]
    ew_curve: list[tuple[int, float]] = [(prep.days[1], ew_eq)]

    for t in range(n_days - 2):
        if config.BTC_SYMBOL in prep.opens:
            o1 = prep.opens[config.BTC_SYMBOL][t + 1]
            o2 = prep.opens[config.BTC_SYMBOL][t + 2]
            if o1 and o2 and o1 > 0:
                btc_eq *= o2 / o1
        btc_curve.append((prep.days[t + 2], btc_eq))

        rets = []
        for sym in prep.universes[t]:
            o1 = prep.opens[sym][t + 1]
            o2 = prep.opens[sym][t + 2]
            if o1 and o2 and o1 > 0:
                rets.append(o2 / o1 - 1.0)
        if rets:
            ew_eq *= 1.0 + fmean(rets)
        ew_curve.append((prep.days[t + 2], ew_eq))

    return {
        "btc": [{"time": ts // 1000, "value": round(val, 2)} for ts, val in btc_curve],
        "ew": [{"time": ts // 1000, "value": round(val, 2)} for ts, val in ew_curve],
        "btc_metrics": compute_equity_metrics(btc_curve).to_dict(),
        "ew_metrics": compute_equity_metrics(ew_curve).to_dict(),
    }


_CACHE_LOCK = threading.Lock()
_PREPARED_CACHE: dict[tuple[Any, ...], PreparedXsPanel] = {}
_BACKTEST_CACHE: dict[tuple[Any, ...], dict[str, Any]] = {}
_MAX_CACHE_ENTRIES = 16


def _get_prepared_xs_panel(
    market_data_dir: Path | None,
    *,
    start_date: str,
    top_n: int,
) -> tuple[tuple[Any, ...], PreparedXsPanel]:
    data_dir = Path(market_data_dir) if market_data_dir else MARKET_DATA_DIR
    fp = market_dir_fingerprint(data_dir, "1d")
    utc_day = int(time.time() // 86400)
    key = (fp, utc_day, start_date, top_n)
    with _CACHE_LOCK:
        cached = _PREPARED_CACHE.get(key)
        if cached is not None:
            return (fp, utc_day), cached
        panel = load_daily_panel(market_data_dir=data_dir, min_bars=config.MIN_HISTORY_BARS)
        prep = prepare_xs_panel(panel, start_date=start_date, top_n=top_n)
        if len(_PREPARED_CACHE) >= _MAX_CACHE_ENTRIES:
            _PREPARED_CACHE.pop(next(iter(_PREPARED_CACHE)), None)
        _PREPARED_CACHE[key] = prep
        return (fp, utc_day), prep


def compute_rankings(
    *,
    market_data_dir: Path | None = None,
    top_n: int = config.UNIVERSE_TOP_N,
    top_k: int = config.TOP_K,
) -> dict[str, Any]:
    _, prep = _get_prepared_xs_panel(
        market_data_dir,
        start_date=config.DEFAULT_START_DATE,
        top_n=top_n,
    )
    if not prep.days:
        return {"as_of_date": None, "btc_regime": "未知", "btc_throttle_pct": 0.0, "rankings": []}

    t = len(prep.days) - 1
    weights = _select_weights(prep, t, top_k=top_k)
    universe = prep.universes[t]

    rows: list[dict[str, Any]] = []
    for sym in universe:
        sc = prep.scores[sym][t]
        r7 = prep.ret_7d[sym][t]
        r14 = prep.ret_14d[sym][t]
        r30 = prep.ret_30d[sym][t]
        rows.append(
            {
                "symbol": sym,
                "close": prep.closes[sym][t],
                "ret_7d_pct": round(r7 * 100.0, 2) if r7 is not None else None,
                "ret_14d_pct": round(r14 * 100.0, 2) if r14 is not None else None,
                "ret_30d_pct": round(r30 * 100.0, 2) if r30 is not None else None,
                "daily_vol_pct": round(prep.daily_vol[sym][t] * 100.0, 2),
                "score": round(sc, 3) if sc is not None else -999.0,
                "selected": sym in weights,
                "target_weight_pct": round(weights.get(sym, 0.0) * 100.0, 2),
            }
        )
    rows.sort(key=lambda r: (-r["target_weight_pct"], -r["score"], r["symbol"]))
    as_of = datetime.fromtimestamp(prep.days[t] / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
    return {
        "as_of_date": as_of,
        "btc_regime": prep.btc_regime_label[t],
        "btc_throttle_pct": round(prep.btc_throttle[t] * 100.0, 0),
        "total_weight_pct": round(sum(weights.values()) * 100.0, 2),
        "rankings": rows,
    }


def run_backtest(
    *,
    market_data_dir: Path | None = None,
    start_date: str = config.DEFAULT_START_DATE,
    rebalance_days: int = config.REBALANCE_DAYS,
    top_k: int = config.TOP_K,
) -> dict[str, Any]:
    data_dir = Path(market_data_dir) if market_data_dir else MARKET_DATA_DIR
    fp = market_dir_fingerprint(data_dir, "1d")
    utc_day = int(time.time() // 86400)
    bt_key = (fp, utc_day, start_date, rebalance_days, top_k)
    with _CACHE_LOCK:
        cached = _BACKTEST_CACHE.get(bt_key)
        if cached is not None:
            return cached

    _, prep = _get_prepared_xs_panel(data_dir, start_date=start_date, top_n=config.UNIVERSE_TOP_N)
    sim = simulate_xs(prep, rebalance_days=rebalance_days, top_k=top_k)
    bench = _benchmark_curves(prep)
    result = {
        "start_date": start_date,
        "rebalance_days": rebalance_days,
        "top_k": top_k,
        "metrics": sim["metrics"],
        "avg_weekly_turnover_pct": sim["avg_weekly_turnover_pct"],
        "avg_invested_pct": sim["avg_invested_pct"],
        "equity_curve": [{"time": ts // 1000, "value": round(val, 2)} for ts, val in sim["equity_curve"]],
        "benchmarks": bench,
    }
    with _CACHE_LOCK:
        if len(_BACKTEST_CACHE) >= _MAX_CACHE_ENTRIES:
            _BACKTEST_CACHE.pop(next(iter(_BACKTEST_CACHE)), None)
        _BACKTEST_CACHE[bt_key] = result
    return result
