"""Unified multi-strategy research registry, chart overlays, and replay dispatcher."""

from __future__ import annotations

import math
import time
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any

from crypto_core.market_data import list_cached_symbols, load_symbol_candles
from crypto_core.registry import StrategyMeta
from projects.single_coin_ta.clients.binance import VisionKlineClient, closed_candles
from projects.single_coin_ta.config import settings
from projects.single_coin_ta.services import (
    indicator_service,
    plan_service,
    price_action_service as pa1,
    price_action_v2_service as pa2,
    replay_service,
    signal_service,
    validation_service,
)

STRATEGIES: tuple[StrategyMeta, ...] = (
    StrategyMeta(
        id="donchian_v01",
        name="日线趋势唐奇安突破",
        version="v0.1",
        status="research_failed",
        validation_passed=False,
        summary="210日均线上升状态 + 20日唐奇安突破 + 2x/3x ATR 追踪止损。滚动样本外 3/5 折为正、参数可迁移 2/5，未通过全部 5 条预注册门限。",
        gates=(
            {"name": "≥4/5 折 test 期望为正", "passed": False, "detail": "3/5 折为正"},
            {"name": "合并 test PF ≥ 1.15", "passed": True, "detail": "PF 2.954"},
            {"name": "扣 0.3pp 成本后净收益 > 0", "passed": True, "detail": "+526.20% (+1.183R/笔)"},
            {"name": "≥4/5 折选中同一格参数", "passed": False, "detail": "2/5 折"},
            {"name": "显著优于随机入场 (p < 0.05)", "passed": True, "detail": "p = 0.005"},
        ),
    ),
    StrategyMeta(
        id="price_action_v02",
        name="Brando 独立防守事件",
        version="v0.2",
        status="research_failed",
        validation_passed=False,
        summary="7 天 / 1 ATR 独立防守事件定义水平位。双池验证均未击败随机水平位，按停止条件保留为纯研究。",
        gates=(
            {"name": "交易数 ≥ 100", "passed": True, "detail": "固定池 334 / 全缓存池 401"},
            {"name": "至少 4/5 折为正", "passed": True, "detail": "固定池 4/5 / 全缓存池 5/5"},
            {"name": "净期望 > 0 且 PF ≥ 1.15", "passed": True, "detail": "+0.433R, PF 1.349"},
            {"name": "随机水平位 p ≤ 0.05", "passed": False, "detail": "固定池 p=0.383 / 全池 p=0.224"},
            {"name": "随机入场 p ≤ 0.05", "passed": False, "detail": "固定池 p=0.050 / 全池 p=0.054"},
        ),
    ),
)

STRATEGY_MAP = {item.id: item for item in STRATEGIES}


def _safe_float(value: float | None) -> float | None:
    if value is None:
        return None
    if not math.isfinite(value):
        return None
    return float(value)


def _start_ms(start_date: str | None) -> int | None:
    if not start_date:
        return None
    parsed = datetime.strptime(start_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    return int(parsed.timestamp() * 1000)


def analyze_symbol(
    symbol: str,
    *,
    strategy_id: str = "donchian_v01",
    limit: int = 240,
    allow_network: bool = False,
) -> dict[str, Any]:
    if strategy_id not in STRATEGY_MAP:
        raise KeyError(f"Unknown strategy: {strategy_id}")

    sym = symbol.strip().upper()
    client = VisionKlineClient(data_dir=settings.MARKET_DATA_DIR)
    now_ms = int(time.time() * 1000)
    daily = closed_candles(client.load(sym), interval_ms=settings.DAY_MS, now_ms=now_ms)
    if not daily and allow_network:
        fetched, _ = load_symbol_candles(
            sym,
            interval="1d",
            limit=1000,
            allow_network=True,
            market_data_dir=settings.MARKET_DATA_DIR,
        )
        daily = closed_candles(fetched, interval_ms=settings.DAY_MS, now_ms=now_ms)
    if not daily:
        raise FileNotFoundError(f"No cached daily klines for {sym}")

    btc_raw = client.load(settings.REGIME_RS_BENCHMARK)
    btc_daily = closed_candles(btc_raw, interval_ms=settings.DAY_MS, now_ms=now_ms) if btc_raw else []

    strategy_meta = STRATEGY_MAP[strategy_id].to_dict()
    window = daily[-limit:] if limit > 0 else daily
    offset = len(daily) - len(window)

    if strategy_id == "donchian_v01":
        sig = signal_service.evaluate(sym, daily, now_ms=now_ms, btc_daily=btc_daily or None)
        plan = plan_service.plan_position(sym, sig.entry_price, sig.stop_price) if sig.triggered else None

        closes = [c.close for c in daily]
        ma_full = indicator_service.sma_series(closes, settings.REGIME_MA_LONG_BARS)
        dc_full = indicator_service.donchian_upper_series(daily, settings.ENTRY_DONCHIAN_BARS)
        atr_full = indicator_service.atr_series(daily, settings.EXIT_ATR_BARS)

        ma_points = []
        dc_points = []
        stop_points = []
        for idx, candle in enumerate(window):
            ts = candle.open_time_ms // 1000
            raw_idx = offset + idx
            if ma_full[raw_idx] is not None:
                ma_points.append({"time": ts, "value": round(float(ma_full[raw_idx]), 8)})
            if dc_full[raw_idx] is not None:
                dc_points.append({"time": ts, "value": round(float(dc_full[raw_idx]), 8)})
            if atr_full[raw_idx] is not None:
                stop_val = candle.close - settings.EXIT_STOP_ATR_MULT * float(atr_full[raw_idx])
                if stop_val > 0:
                    stop_points.append({"time": ts, "value": round(stop_val, 8)})

        return {
            "symbol": sym,
            "strategy": strategy_meta,
            "as_of_ms": sig.as_of_ms,
            "bar_count": len(daily),
            "regime": {
                "state": sig.regime.state,
                "tradable": sig.regime.tradable,
                "ma_long": _safe_float(sig.regime.ma_long),
                "slope_pct": _safe_float(sig.regime.slope_pct),
                "rs_vs_btc_pp": _safe_float(sig.regime.rs_vs_btc_pp),
                "reasons": list(sig.regime.reasons),
            },
            "signal": {
                "triggered": sig.triggered,
                "entry_price": _safe_float(sig.entry_price),
                "stop_price": _safe_float(sig.stop_price),
                "stop_distance_pct": _safe_float(sig.stop_distance_pct),
                "donchian_upper": _safe_float(sig.donchian_upper),
                "atr": _safe_float(sig.atr),
                "veto_codes": list(sig.veto_codes),
                "notes": list(sig.notes),
            },
            "plan": asdict(plan) if plan else None,
            "overlays": {
                "lines": [
                    {"name": f"MA{settings.REGIME_MA_LONG_BARS}", "color": "#0070f3", "data": ma_points},
                    {"name": f"Donchian({settings.ENTRY_DONCHIAN_BARS})", "color": "#ab570a", "data": dc_points},
                    {"name": f"Stop({settings.EXIT_STOP_ATR_MULT:g}xATR)", "color": "#c50000", "data": stop_points},
                ],
                "price_lines": [
                    x
                    for x in (
                        {"label": "Entry", "price": sig.entry_price, "color": "#171717"}
                        if sig.entry_price
                        else None,
                        {"label": "Stop", "price": sig.stop_price, "color": "#c50000"}
                        if sig.stop_price
                        else None,
                    )
                    if x is not None
                ],
            },
        }

    # Price Action v0.2
    if not btc_daily:
        raise FileNotFoundError("BTCUSDT cached daily klines required for price action market filter")

    setup, levels, atr_val = pa2.analyze_latest(sym, daily, btc_daily)

    price_lines = [
        {"label": f"L({lvl.touches}t)", "price": lvl.price, "color": "#0070f3"}
        for lvl in levels[:8]
    ]
    if setup is not None:
        price_lines.append({"label": "Entry", "price": setup.entry_price, "color": "#137a4b"})
        price_lines.append({"label": "Stop", "price": setup.stop_price, "color": "#c50000"})
        price_lines.append({"label": "Target", "price": setup.target_price, "color": "#7928ca"})

    plan = (
        plan_service.plan_position(sym, setup.entry_price, setup.stop_price)
        if setup is not None
        else None
    )
    stop_dist_pct = (
        (setup.stop_price - setup.entry_price) / setup.entry_price * 100.0
        if setup is not None and setup.entry_price > 0
        else None
    )
    return {
        "symbol": sym,
        "strategy": strategy_meta,
        "as_of_ms": daily[-1].open_time_ms,
        "bar_count": len(daily),
        "regime": {
            "state": setup.market_state if setup else "未触发结构",
            "tradable": setup is not None,
            "ma_long": None,
            "slope_pct": None,
            "rs_vs_btc_pp": None,
            "reasons": [setup.reason] if setup else [f"识别到 {len(levels)} 条活跃水平位，当前无收盘确认信号"],
        },
        "signal": {
            "triggered": setup is not None,
            "entry_price": _safe_float(setup.entry_price) if setup else _safe_float(daily[-1].close),
            "stop_price": _safe_float(setup.stop_price) if setup else None,
            "stop_distance_pct": _safe_float(stop_dist_pct),
            "donchian_upper": _safe_float(setup.target_price) if setup else None,
            "atr": _safe_float(atr_val),
            "veto_codes": [],
            "notes": (
                [
                    f"信号类型: {setup.signal_kind}",
                    f"水平位: {setup.level_price:.6g} (触碰 {setup.touches} 次)",
                    f"目标位: {setup.target_price:.6g} (RR {setup.reward_risk:.2f})",
                ]
                if setup
                else [f"当前活跃水平位数量: {len(levels)}"]
            ),
        },
        "plan": asdict(plan) if plan else None,
        "overlays": {
            "lines": [],
            "price_lines": price_lines,
        },
    }


def run_replay(
    *,
    strategy_id: str = "donchian_v01",
    symbols: list[str] | None = None,
    start_date: str | None = "2021-01-01",
    limit_trades: int = 200,
) -> dict[str, Any]:
    if strategy_id not in STRATEGY_MAP:
        raise KeyError(f"Unknown strategy: {strategy_id}")

    client = VisionKlineClient(data_dir=settings.MARKET_DATA_DIR)
    now_ms = int(time.time() * 1000)
    target_symbols = [s.strip().upper() for s in symbols if s.strip()] if symbols else list(settings.DEFAULT_SYMBOLS)
    cached_set = set(list_cached_symbols("1d", settings.MARKET_DATA_DIR))
    panel: dict[str, list] = {}
    for sym in target_symbols:
        if sym not in cached_set:
            continue
        candles = closed_candles(client.load(sym), interval_ms=settings.DAY_MS, now_ms=now_ms)
        if candles:
            panel[sym] = candles

    if not panel:
        raise FileNotFoundError("No cached daily klines available for selected symbols")

    start_ms = _start_ms(start_date)

    if strategy_id == "donchian_v01":
        portfolio = validation_service.replay_portfolio(panel, start_ms=start_ms)
        st = portfolio.stats
        trades_payload = [
            {
                "symbol": t.symbol,
                "entry_time": t.entry_ms // 1000,
                "exit_time": t.exit_ms // 1000,
                "entry_price": round(t.entry_price, 8),
                "exit_price": round(t.exit_price, 8),
                "r_multiple": round(t.r_multiple, 4),
                "exit_reason": t.exit_reason,
                "holding_days": round((t.exit_ms - t.entry_ms) / settings.DAY_MS, 1),
            }
            for t in portfolio.trades[-limit_trades:]
        ]
        summary = {
            "trades": st.trades,
            "wins": sum(1 for t in portfolio.trades if t.r_multiple > 0),
            "win_rate_pct": round(st.win_rate * 100.0, 2),
            "expectancy_r": round(st.expectancy, 4),
            "profit_factor": round(st.profit_factor, 3) if math.isfinite(st.profit_factor) else None,
            "net_return_pct": round(st.total_return_pct, 2),
            "max_drawdown_pct": round(st.max_drawdown_pct, 2),
        }
        return {
            "strategy": STRATEGY_MAP[strategy_id].to_dict(),
            "symbols": list(portfolio.symbols),
            "start_date": start_date,
            "summary": summary,
            "trades": trades_payload,
        }

    btc_raw = client.load(settings.REGIME_RS_BENCHMARK)
    btc = closed_candles(btc_raw, interval_ms=settings.DAY_MS, now_ms=now_ms)
    if not btc:
        raise FileNotFoundError("BTCUSDT cached daily klines required for price action replay")

    if start_ms is not None:
        panel = {
            sym: [c for c in series if c.open_time_ms >= start_ms - 180 * settings.DAY_MS]
            for sym, series in panel.items()
        }

    raw_trades = pa2.simulate_portfolio(panel, btc)

    if start_ms is not None:
        raw_trades = [t for t in raw_trades if t.entry_ms >= start_ms]

    st = pa1.summarize(raw_trades)
    trades_payload = [
        {
            "symbol": t.symbol,
            "entry_time": t.entry_ms // 1000,
            "exit_time": t.exit_ms // 1000,
            "entry_price": round(t.entry_price, 8),
            "exit_price": round(t.exit_price, 8),
            "r_multiple": round(t.r_multiple, 4),
            "exit_reason": t.exit_reason,
            "holding_days": round(t.holding_days, 1),
        }
        for t in sorted(raw_trades, key=lambda x: x.entry_ms)[-limit_trades:]
    ]
    summary = {
        "trades": st.trades,
        "wins": st.wins,
        "win_rate_pct": round(st.win_rate, 2),
        "expectancy_r": round(st.expectancy_r, 4),
        "profit_factor": round(st.profit_factor, 3) if math.isfinite(st.profit_factor) else None,
        "net_return_pct": round(st.net_return_pct, 2),
        "max_drawdown_pct": round(st.max_drawdown_r, 2),
    }
    return {
        "strategy": STRATEGY_MAP[strategy_id].to_dict(),
        "symbols": sorted(panel.keys()),
        "start_date": start_date,
        "summary": summary,
        "trades": trades_payload,
    }
