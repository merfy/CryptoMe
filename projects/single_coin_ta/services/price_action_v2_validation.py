"""价格行为 v0.2 的预注册验证（docs/06 第 4 节）。"""

from __future__ import annotations

import random
from dataclasses import dataclass, replace
from statistics import fmean, pstdev
from typing import Callable, Optional, Sequence

from projects.single_coin_ta.clients.binance import Candle
from projects.single_coin_ta.config import settings
from projects.single_coin_ta.services import price_action_service as pa
from projects.single_coin_ta.services import price_action_v2_service as v2
from projects.single_coin_ta.services import price_action_validation as pav


@dataclass(frozen=True)
class ValidationReport:
    symbols: tuple[str, ...]
    start_ms: int
    end_ms: int
    combined: pa.Summary
    folds: tuple[pav.FoldResult, ...]
    by_symbol: tuple[tuple[str, int, float], ...]
    no_market_filter: pa.Summary
    level_placebo: pav.PlaceboResult
    entry_placebo: pav.PlaceboResult
    best_year_removed_expectancy: float
    max_symbol_profit_share: float
    gates: tuple[pav.GateResult, ...]
    passed: bool


def _matched_setups(
    panel: dict[str, Sequence[Candle]],
    btc: Sequence[Candle],
    rule_trades: Sequence[pa.Trade],
    prepared: dict[str, Sequence[pa.PivotEvent]],
    params: v2.Params,
    level_provider: Optional[Callable[..., list[pa.Level]]] = None,
) -> list[tuple[pa.Trade, pa.Setup]]:
    level_provider = level_provider or v2.CachedLevelProvider()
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
    return matched


def _random_entry_setup(
    candles: Sequence[Candle],
    trade: pa.Trade,
    setup: pa.Setup,
    signal_index: int,
    params: pa.Params,
) -> pa.Setup:
    """在随机收盘日重建同一止损/目标百分比几何，次日开盘成交。"""
    entry_index = signal_index + 1
    if entry_index >= len(candles):
        raise ValueError("random entry must have a next daily open")
    original_stop_pct = (
        trade.entry_price - trade.stop_price
    ) / trade.entry_price
    original_target_pct = (
        trade.target_price - trade.entry_price
    ) / trade.entry_price
    if original_stop_pct <= 0 or original_target_pct <= 0:
        raise ValueError("trade geometry must bracket the entry price")

    entry_price = candles[entry_index].open
    stop_price = entry_price * (1.0 - original_stop_pct)
    target_price = entry_price * (1.0 + original_target_pct)
    stop_distance_pct = original_stop_pct * 100.0
    position_pct = min(
        params.max_position_pct,
        setup.risk_budget_pct * 100.0 / stop_distance_pct,
    )
    return replace(
        setup,
        signal_index=signal_index,
        signal_ms=candles[signal_index].open_time_ms,
        level_price=stop_price,
        stop_price=stop_price,
        stop_distance_pct=stop_distance_pct,
        target_price=target_price,
        reward_risk=original_target_pct / original_stop_pct,
        risk_pct=position_pct * stop_distance_pct / 100.0,
        position_pct=position_pct,
    )


def _fold_index(entry_ms: int, cuts: Sequence[int]) -> int:
    for index in range(len(cuts) - 1):
        if cuts[index] <= entry_ms < cuts[index + 1]:
            return index
    raise ValueError(f"trade entry {entry_ms} is outside validation folds")


def _eligible_dates(
    candles: Sequence[Candle], start_ms: int, end_ms: int
) -> tuple[int, ...]:
    """同一折内、收盘触发后仍有下一根日线开盘的随机信号日。"""
    return tuple(
        index
        for index in range(max(0, len(candles) - 1))
        if start_ms <= candles[index].open_time_ms < end_ms
        and candles[index + 1].open_time_ms < end_ms
    )


def random_entry_control(
    panel: dict[str, Sequence[Candle]],
    btc: Sequence[Candle],
    *,
    cuts: Sequence[int],
    iterations: int,
    rule_trades: Sequence[pa.Trade],
    pivots_by_symbol: Optional[
        dict[str, Sequence[pa.PivotEvent]]
    ] = None,
    params: Optional[v2.Params] = None,
    seed: int = 20_261_106,
    level_provider: Optional[Callable[..., list[pa.Level]]] = None,
) -> pav.PlaceboResult:
    """保持币种、折、风险档位和价格几何，随机替换入场日期。"""
    params = params or v2.Params()
    prepared = pivots_by_symbol or {
        symbol: pa.prepare_pivots(candles, params)
        for symbol, candles in panel.items()
    }
    matched = _matched_setups(
        panel,
        btc,
        rule_trades,
        prepared,
        params,
        level_provider,
    )
    entries: list[tuple[pa.Trade, pa.Setup, int]] = []
    date_cache: dict[tuple[str, int], tuple[int, ...]] = {}
    for trade, setup in matched:
        fold = _fold_index(trade.entry_ms, cuts)
        cache_key = (trade.symbol, fold)
        if cache_key not in date_cache:
            date_cache[cache_key] = _eligible_dates(
                panel[trade.symbol], cuts[fold], cuts[fold + 1]
            )
        if not date_cache[cache_key]:
            raise ValueError(
                f"no random entry dates for {trade.symbol} fold {fold + 1}"
            )
        entries.append((trade, setup, fold))

    rng = random.Random(seed)
    values: list[float] = []
    trade_counts: list[int] = []
    for _ in range(iterations):
        random_trades: list[pa.Trade] = []
        for trade, setup, fold in entries:
            signal_index = rng.choice(date_cache[(trade.symbol, fold)])
            random_setup = _random_entry_setup(
                panel[trade.symbol],
                trade,
                setup,
                signal_index,
                params,
            )
            random_trade = pa._trade_from_setup(
                trade.symbol,
                panel[trade.symbol],
                random_setup,
                params,
            )
            if random_trade is None:
                raise ValueError(
                    f"random entry disappeared for {trade.symbol}"
                )
            random_trades.append(random_trade)
        summary = pa.summarize(random_trades)
        values.append(summary.expectancy_r)
        trade_counts.append(summary.trades)

    rule = pa.summarize(rule_trades)
    extreme = sum(value >= rule.expectancy_r for value in values)
    return pav.PlaceboResult(
        iterations=iterations,
        rule_expectancy=rule.expectancy_r,
        rule_trades=rule.trades,
        control_mean=fmean(values) if values else 0.0,
        control_std=pstdev(values) if len(values) > 1 else 0.0,
        mean_control_trades=fmean(trade_counts) if trade_counts else 0.0,
        p_value=(extreme + 1) / (iterations + 1),
    )


def _gates(
    combined: pa.Summary,
    folds: Sequence[pav.FoldResult],
    level_placebo: pav.PlaceboResult,
    entry_placebo: pav.PlaceboResult,
    best_year_removed: float,
    max_symbol_share: float,
) -> tuple[pav.GateResult, ...]:
    positive_folds = sum(fold.expectancy_r > 0 for fold in folds)
    required_positive = min(4, len(folds))
    return (
        pav.GateResult(
            "trades",
            "总交易数 ≥ 100",
            combined.trades >= 100,
            f"{combined.trades} 笔",
        ),
        pav.GateResult(
            "positive_folds",
            f"{len(folds)} 折至少 {required_positive} 折净期望为正",
            positive_folds >= required_positive,
            f"{positive_folds}/{len(folds)} 折为正",
        ),
        pav.GateResult(
            "expectancy",
            "合并净期望 > 0，且 PF ≥ 1.15",
            combined.expectancy_r > 0 and combined.profit_factor >= 1.15,
            (
                f"{combined.expectancy_r:+.3f}R，"
                f"PF {combined.profit_factor:.3f}"
            ),
        ),
        pav.GateResult(
            "level_placebo",
            "随机水平位对照 p ≤ 0.05，且规则期望更高",
            (
                level_placebo.p_value <= 0.05
                and level_placebo.rule_expectancy
                > level_placebo.control_mean
            ),
            (
                f"p={level_placebo.p_value:.3f}，"
                f"对照均值 {level_placebo.control_mean:+.3f}R"
            ),
        ),
        pav.GateResult(
            "entry_placebo",
            "随机入场对照 p ≤ 0.05，且规则期望更高",
            (
                entry_placebo.p_value <= 0.05
                and entry_placebo.rule_expectancy
                > entry_placebo.control_mean
            ),
            (
                f"p={entry_placebo.p_value:.3f}，"
                f"对照均值 {entry_placebo.control_mean:+.3f}R"
            ),
        ),
        pav.GateResult(
            "best_year_removed",
            "去掉表现最好的年份后净期望仍为正",
            best_year_removed > 0,
            f"{best_year_removed:+.3f}R",
        ),
        pav.GateResult(
            "symbol_concentration",
            "单一币种贡献不超过总毛利润 50%",
            max_symbol_share <= 0.50,
            f"最高 {max_symbol_share:.1%}",
        ),
    )


def validate(
    panel: dict[str, Sequence[Candle]],
    btc: Sequence[Candle],
    *,
    start_ms: int,
    folds: int = 5,
    iterations: int = 500,
    params: Optional[v2.Params] = None,
    seed: int = 20_261_105,
) -> ValidationReport:
    if folds < 1:
        raise ValueError("folds must be positive")
    if iterations < 1:
        raise ValueError("iterations must be positive")
    params = params or v2.Params()
    end_ms = max(
        candles[-1].open_time_ms + settings.DAY_MS
        for candles in panel.values()
        if candles
    )
    cuts = pav._cut_points(start_ms, end_ms, folds)
    prepared = {
        symbol: pa.prepare_pivots(candles, params)
        for symbol, candles in panel.items()
    }
    level_provider = v2.CachedLevelProvider()
    portfolio = pa.simulate_portfolio(
        panel,
        btc,
        params=params,
        max_positions=settings.PLAN_MAX_POSITIONS,
        pivots_by_symbol=prepared,
        level_provider=level_provider,
    )
    trades = pav._trades_in_window(portfolio, start_ms, end_ms)
    combined = pa.summarize(trades)

    fold_rows: list[pav.FoldResult] = []
    for index in range(folds):
        fold_trades = pav._trades_in_window(
            trades, cuts[index], cuts[index + 1]
        )
        summary = pa.summarize(fold_trades)
        fold_rows.append(
            pav.FoldResult(
                fold=index + 1,
                start_ms=cuts[index],
                end_ms=cuts[index + 1],
                trades=summary.trades,
                expectancy_r=summary.expectancy_r,
                profit_factor=summary.profit_factor,
                total_r=summary.total_r,
            )
        )

    no_filter = pav._portfolio_summary(
        panel,
        btc,
        start_ms=start_ms,
        end_ms=end_ms,
        pivots_by_symbol=prepared,
        use_market_filter=False,
        params=params,
        level_provider=level_provider,
    )
    level_placebo = pav.placebo_control(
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
    entry_placebo = random_entry_control(
        panel,
        btc,
        cuts=cuts,
        iterations=iterations,
        rule_trades=trades,
        pivots_by_symbol=prepared,
        params=params,
        seed=seed + 1,
        level_provider=level_provider,
    )
    best_year_removed = pav._best_year_removed_expectancy(trades)
    max_symbol_share = pav._profit_share(trades)
    gates = _gates(
        combined,
        fold_rows,
        level_placebo,
        entry_placebo,
        best_year_removed,
        max_symbol_share,
    )
    return ValidationReport(
        symbols=tuple(sorted(panel)),
        start_ms=start_ms,
        end_ms=end_ms,
        combined=combined,
        folds=tuple(fold_rows),
        by_symbol=pav._by_symbol(trades),
        no_market_filter=no_filter,
        level_placebo=level_placebo,
        entry_placebo=entry_placebo,
        best_year_removed_expectancy=best_year_removed,
        max_symbol_profit_share=max_symbol_share,
        gates=gates,
        passed=all(gate.passed for gate in gates),
    )
