"""Brando 价格行为规则的预注册验证（docs/05 第 6 节）。"""

from __future__ import annotations

import random
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from statistics import fmean, pstdev
from typing import Callable, Optional, Sequence

from projects.single_coin_ta.clients.binance import Candle
from projects.single_coin_ta.config import settings
from projects.single_coin_ta.services import price_action_service as pa


@dataclass(frozen=True)
class FoldResult:
    fold: int
    start_ms: int
    end_ms: int
    trades: int
    expectancy_r: float
    profit_factor: float
    total_r: float


@dataclass(frozen=True)
class PlaceboResult:
    iterations: int
    rule_expectancy: float
    rule_trades: int
    control_mean: float
    control_std: float
    mean_control_trades: float
    p_value: float


@dataclass(frozen=True)
class GateResult:
    key: str
    label: str
    passed: bool
    detail: str


@dataclass(frozen=True)
class ValidationReport:
    symbols: tuple[str, ...]
    start_ms: int
    end_ms: int
    combined: pa.Summary
    folds: tuple[FoldResult, ...]
    by_symbol: tuple[tuple[str, int, float], ...]
    no_market_filter: pa.Summary
    placebo: PlaceboResult
    best_year_removed_expectancy: float
    max_symbol_profit_share: float
    gates: tuple[GateResult, ...]
    passed: bool


def _cut_points(start_ms: int, end_ms: int, folds: int) -> list[int]:
    span = end_ms - start_ms
    return [
        start_ms + span * index // folds
        for index in range(folds + 1)
    ]


def _trades_in_window(
    trades: Sequence[pa.Trade], start_ms: int, end_ms: int
) -> list[pa.Trade]:
    return [
        trade
        for trade in trades
        if start_ms <= trade.entry_ms < end_ms
    ]


def _by_symbol(
    trades: Sequence[pa.Trade],
) -> tuple[tuple[str, int, float], ...]:
    grouped: dict[str, list[float]] = {}
    for trade in trades:
        grouped.setdefault(trade.symbol, []).append(trade.r_multiple)
    return tuple(
        (symbol, len(values), fmean(values))
        for symbol, values in sorted(grouped.items())
    )


def _best_year_removed_expectancy(trades: Sequence[pa.Trade]) -> float:
    years: dict[int, list[float]] = {}
    for trade in trades:
        year = datetime.fromtimestamp(
            trade.exit_ms / 1000, tz=timezone.utc
        ).year
        years.setdefault(year, []).append(trade.r_multiple)
    if not years:
        return 0.0
    totals = {
        year: sum(values)
        for year, values in years.items()
    }
    excluded = max(totals, key=totals.get)
    remaining = [
        value
        for year, values in years.items()
        if year != excluded
        for value in values
    ]
    return fmean(remaining) if remaining else 0.0


def _profit_share(trades: Sequence[pa.Trade]) -> float:
    grouped: dict[str, float] = {}
    for trade in trades:
        grouped[trade.symbol] = (
            grouped.get(trade.symbol, 0.0) + trade.r_multiple
        )
    gross_profit = sum(max(value, 0.0) for value in grouped.values())
    if gross_profit <= 0:
        return 1.0
    return max(grouped.values()) / gross_profit


def _shift_setup_levels(
    setup: pa.Setup,
    entry_price: float,
    jitter: float,
    params: pa.Params,
) -> pa.Setup:
    """平移止损/目标，同时确保成交价仍严格位于两者之间。"""
    target_gap = 1.0 - entry_price / setup.target_price
    stop_gap = entry_price / setup.stop_price - 1.0
    max_jitter = min(0.10, target_gap / 2.0, stop_gap / 2.0)
    factor = 1.0 + min(max(jitter, -1.0), 1.0) * max_jitter
    stop_price = setup.stop_price * factor
    target_price = setup.target_price * factor
    if not (stop_price < entry_price < target_price):
        raise ValueError("shifted levels must bracket the entry price")

    stop_distance_pct = (entry_price - stop_price) / entry_price * 100.0
    position_pct = min(
        params.max_position_pct,
        setup.risk_budget_pct * 100.0 / stop_distance_pct,
    )
    return replace(
        setup,
        stop_price=stop_price,
        stop_distance_pct=stop_distance_pct,
        target_price=target_price,
        reward_risk=(target_price - entry_price) / (entry_price - stop_price),
        risk_pct=position_pct * stop_distance_pct / 100.0,
        position_pct=position_pct,
    )


def _portfolio_summary(
    panel: dict[str, Sequence[Candle]],
    btc: Sequence[Candle],
    *,
    start_ms: int,
    end_ms: int,
    pivots_by_symbol: Optional[dict[str, Sequence[pa.PivotEvent]]] = None,
    use_market_filter: bool = True,
    params: Optional[pa.Params] = None,
    level_provider: Optional[Callable[..., list[pa.Level]]] = None,
) -> pa.Summary:
    trades = pa.simulate_portfolio(
        panel,
        btc,
        params=params,
        max_positions=settings.PLAN_MAX_POSITIONS,
        pivots_by_symbol=pivots_by_symbol,
        use_market_filter=use_market_filter,
        level_provider=level_provider,
    )
    return pa.summarize(_trades_in_window(trades, start_ms, end_ms))


def placebo_control(
    panel: dict[str, Sequence[Candle]],
    btc: Sequence[Candle],
    *,
    start_ms: int,
    end_ms: int,
    iterations: int,
    rule_trades: Sequence[pa.Trade],
    pivots_by_symbol: Optional[dict[str, Sequence[pa.PivotEvent]]] = None,
    params: Optional[pa.Params] = None,
    seed: int = 20_261_105,
    level_provider: Optional[Callable[..., list[pa.Level]]] = None,
) -> PlaceboResult:
    """保持规则入场不变，只随机平移每笔交易的止损/目标水平。"""
    params = params or pa.Params()
    prepared = pivots_by_symbol or {
        symbol: pa.prepare_pivots(candles, params)
        for symbol, candles in panel.items()
    }
    setups: dict[tuple[str, int, int], pa.Setup] = {}
    for symbol in sorted(panel):
        for candidate in pa.candidate_trades(
            symbol,
            panel[symbol],
            btc,
            params=params,
            pivots=prepared.get(symbol),
            level_provider=level_provider,
        ):
            key = (
                candidate.trade.symbol,
                candidate.trade.signal_ms,
                candidate.trade.entry_ms,
            )
            setups[key] = candidate.setup

    matched: list[tuple[pa.Trade, pa.Setup]] = []
    for trade in rule_trades:
        key = (trade.symbol, trade.signal_ms, trade.entry_ms)
        setup = setups.get(key)
        if setup is None:
            raise ValueError(f"missing setup for selected trade {key!r}")
        matched.append((trade, setup))

    rng = random.Random(seed)
    values: list[float] = []
    trade_counts: list[int] = []
    for _ in range(iterations):
        shifted_trades: list[pa.Trade] = []
        for trade, setup in matched:
            shifted_setup = _shift_setup_levels(
                setup,
                trade.entry_price,
                rng.uniform(-1.0, 1.0),
                params,
            )
            shifted_trade = pa._trade_from_setup(
                trade.symbol,
                panel[trade.symbol],
                shifted_setup,
                params,
            )
            if shifted_trade is None:
                raise ValueError(f"shifted trade disappeared for {trade.symbol}")
            shifted_trades.append(shifted_trade)
        summary = pa.summarize(
            _trades_in_window(shifted_trades, start_ms, end_ms)
        )
        values.append(summary.expectancy_r)
        trade_counts.append(summary.trades)

    rule = pa.summarize(rule_trades)
    extreme = sum(value >= rule.expectancy_r for value in values)
    return PlaceboResult(
        iterations=iterations,
        rule_expectancy=rule.expectancy_r,
        rule_trades=rule.trades,
        control_mean=fmean(values) if values else 0.0,
        control_std=pstdev(values) if len(values) > 1 else 0.0,
        mean_control_trades=fmean(trade_counts) if trade_counts else 0.0,
        p_value=(extreme + 1) / (iterations + 1),
    )


def validate(
    panel: dict[str, Sequence[Candle]],
    btc: Sequence[Candle],
    *,
    start_ms: int,
    folds: int = 5,
    iterations: int = 100,
    params: Optional[pa.Params] = None,
    seed: int = 20_261_105,
    level_provider: Optional[Callable[..., list[pa.Level]]] = None,
) -> ValidationReport:
    if folds < 1:
        raise ValueError("folds must be positive")
    if iterations < 1:
        raise ValueError("iterations must be positive")
    params = params or pa.Params()
    end_ms = max(
        candles[-1].open_time_ms + settings.DAY_MS
        for candles in panel.values()
        if candles
    )
    cuts = _cut_points(start_ms, end_ms, folds)
    prepared = {
        symbol: pa.prepare_pivots(candles, params)
        for symbol, candles in panel.items()
    }
    portfolio = pa.simulate_portfolio(
        panel,
        btc,
        params=params,
        max_positions=settings.PLAN_MAX_POSITIONS,
        pivots_by_symbol=prepared,
        level_provider=level_provider,
    )
    trades = _trades_in_window(portfolio, start_ms, end_ms)
    combined = pa.summarize(trades)

    fold_rows: list[FoldResult] = []
    for index in range(folds):
        fold_trades = _trades_in_window(trades, cuts[index], cuts[index + 1])
        summary = pa.summarize(fold_trades)
        fold_rows.append(
            FoldResult(
                fold=index + 1,
                start_ms=cuts[index],
                end_ms=cuts[index + 1],
                trades=summary.trades,
                expectancy_r=summary.expectancy_r,
                profit_factor=summary.profit_factor,
                total_r=summary.total_r,
            )
        )

    no_filter = _portfolio_summary(
        panel,
        btc,
        start_ms=start_ms,
        end_ms=end_ms,
        pivots_by_symbol=prepared,
        use_market_filter=False,
        params=params,
        level_provider=level_provider,
    )
    placebo = placebo_control(
        panel,
        btc,
        start_ms=start_ms,
        end_ms=end_ms,
        iterations=iterations,
        rule_trades=trades,
        pivots_by_symbol=prepared,
        params=params,
        seed=seed,
        level_provider=level_provider,
    )
    best_year_removed = _best_year_removed_expectancy(trades)
    max_symbol_share = _profit_share(trades)
    positive_folds = sum(fold.expectancy_r > 0 for fold in fold_rows)
    gates = (
        GateResult(
            "trades",
            "总交易数 ≥ 100",
            combined.trades >= 100,
            f"{combined.trades} 笔",
        ),
        GateResult(
            "positive_folds",
            "5 折至少 4 折净期望为正",
            positive_folds >= 4,
            f"{positive_folds}/{folds} 折为正",
        ),
        GateResult(
            "expectancy",
            "合并净期望 > 0，且 PF ≥ 1.15",
            combined.expectancy_r > 0 and combined.profit_factor >= 1.15,
            (
                f"{combined.expectancy_r:+.3f}R，"
                f"PF {combined.profit_factor:.3f}"
            ),
        ),
        GateResult(
            "placebo",
            "随机水平位平移对照不能达到同等收益（p ≤ 0.05）",
            (
                placebo.p_value <= 0.05
                and placebo.rule_expectancy > placebo.control_mean
            ),
            (
                f"p={placebo.p_value:.3f}，"
                f"对照均值 {placebo.control_mean:+.3f}R"
            ),
        ),
        GateResult(
            "best_year_removed",
            "去掉表现最好的年份后净期望仍为正",
            best_year_removed > 0,
            f"{best_year_removed:+.3f}R",
        ),
        GateResult(
            "symbol_concentration",
            "单一币种贡献不超过总毛利润 50%",
            max_symbol_share <= 0.50,
            f"最高 {max_symbol_share:.1%}",
        ),
    )
    return ValidationReport(
        symbols=tuple(sorted(panel)),
        start_ms=start_ms,
        end_ms=end_ms,
        combined=combined,
        folds=tuple(fold_rows),
        by_symbol=_by_symbol(trades),
        no_market_filter=no_filter,
        placebo=placebo,
        best_year_removed_expectancy=best_year_removed,
        max_symbol_profit_share=max_symbol_share,
        gates=gates,
        passed=all(gate.passed for gate in gates),
    )
