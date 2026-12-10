"""point-in-time 单币回放（docs/03 第 4.2~4.3 节 + 第 6.6 节的自查清单）。

一个仓位、一次一笔，只用 `daily[:t]` 判定、第 `t+1` 根开盘成交。四条铁律：

1. 唐奇安通道**不含当前 bar**（用 `donchian_upper_series`，它天然只看左边）；
2. 所有指标只用已收盘 K 线：均线、斜率、ATR 都是因果递推，第 `t` 个值只依赖 `0..t`；
3. 成交在第 `t+1` 根**开盘**，不做「盘中挂单必成交」的乐观假设；
4. 同一根 K 线内既触及追踪止损又创出新高时按**先触止损**处理 —— 出场条件只看
   `close[t] < trail[t]`，而 `trail[t]` 用的是 `close[t-n..t-1]`，所以当根的新高
   根本没机会把止损抬上去，最坏情况口径是天然成立的。

R 的口径：1R = 初始止损距离（`entry - stop0`）。**`Trade.r_multiple` 是扣掉往返
成本之后的净 R**（0.3pp 折算成 R 再减），因为第 6.4 节的通过线全是扣成本后的数。

`entry_mode="random"` 是对照组（第 6.4 节第 5 条）：随机日期入场 + 同样的 ATR
追踪止损，用来回答「收益到底是入场规则挣的，还是止损规则挣的」。
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from statistics import fmean, pstdev
from typing import Optional, Sequence

from projects.single_coin_ta.clients.binance import Candle
from projects.single_coin_ta.config import settings
from projects.single_coin_ta.services import indicator_service, plan_service, regime_service

ENTRY_MODE_RULE = "rule"
ENTRY_MODE_RANDOM = "random"


@dataclass(frozen=True)
class Trade:
    symbol: str
    entry_ms: int
    entry_price: float
    exit_ms: int
    exit_price: float
    r_multiple: float  # 净 R（已扣往返成本）
    mae_r: float       # 最大不利偏移
    mfe_r: float       # 最大有利偏移
    exit_reason: str


@dataclass(frozen=True)
class ReplayStats:
    trades: int
    win_rate: float
    expectancy: float          # 单笔期望（净 R）
    profit_factor: float
    max_drawdown_pct: float
    total_return_pct: float
    net_cost_pp: float


@dataclass(frozen=True)
class ReplayResult:
    symbol: str
    trades: tuple[Trade, ...]
    stats: ReplayStats
    params: dict               # 参数快照，落盘时必须带上
    rule_version: str


def cost_in_r(entry_price: float, risk_per_unit: float, cost_pct: float = settings.ROUND_TRIP_COST_PCT) -> float:
    """往返成本折算成 R。成本是价格的百分比，除以止损距离（价格）就变成 R。"""
    if risk_per_unit <= 0:
        return 0.0
    return (cost_pct / 100.0) * entry_price / risk_per_unit


def net_r(
    gross_r: float,
    entry_price: float,
    risk_per_unit: float,
    cost_pct: float = settings.ROUND_TRIP_COST_PCT,
) -> float:
    """毛 R → 净 R。"""
    return gross_r - cost_in_r(entry_price, risk_per_unit, cost_pct)


@dataclass(frozen=True)
class _Series:
    """一只币算一次、被所有参数格复用的指标序列。"""

    closes: list[float]
    highs: list[float]
    lows: list[float]
    ma: list[Optional[float]]
    slope: list[Optional[float]]
    atr: list[Optional[float]]
    upper: list[Optional[float]]


def _prepare(daily: Sequence[Candle], cfg: dict) -> _Series:
    closes = [c.close for c in daily]
    ma = indicator_service.sma_series(closes, int(cfg["REGIME_MA_LONG_BARS"]))
    return _Series(
        closes=closes,
        highs=[c.high for c in daily],
        lows=[c.low for c in daily],
        ma=ma,
        slope=indicator_service.slope_pct_series(ma, int(cfg["REGIME_SLOPE_BARS"])),
        atr=indicator_service.atr_series(daily, int(cfg["EXIT_ATR_BARS"])),
        upper=indicator_service.donchian_upper_series(
            daily, int(cfg["ENTRY_DONCHIAN_BARS"])
        ),
    )


def rule_entry_indices(daily: Sequence[Candle], series: _Series, cfg: dict) -> list[int]:
    """所有「状态上升 + 收盘突破通道」的决策 bar。成交发生在这些 bar 的下一根开盘。"""
    min_bars = int(cfg["REGIME_MIN_HISTORY_BARS"])
    entries: list[int] = []
    for index in range(len(daily)):
        if index >= len(daily) - 1:
            break
        upper = series.upper[index]
        if upper is None:
            continue
        _, tradable = regime_service.state_at(
            series.closes[index],
            series.ma[index],
            series.slope[index],
            history_bars=index + 1,
            min_history_bars=min_bars,
        )
        if tradable and series.closes[index] > upper:
            entries.append(index)
    return entries


def random_entry_indices(
    daily: Sequence[Candle], cfg: dict, count: int, rng: random.Random
) -> list[int]:
    """对照组用的随机入场点：在「历史够长」的所有 bar 里均匀抽 count 个。

    刻意**不套状态过滤**：第 6.4 节第 5 条要问的正是「状态层 + 通道这一整套入场
    条件有没有用」，把状态层留着就等于对照了个半成品。
    """
    min_bars = int(cfg["REGIME_MIN_HISTORY_BARS"])
    candidates = list(range(min_bars - 1, max(min_bars - 1, len(daily) - 1)))
    if count <= 0 or not candidates:
        return []
    count = min(count, len(candidates))
    return sorted(rng.sample(candidates, count))


def _simulate(
    symbol: str,
    daily: Sequence[Candle],
    series: _Series,
    entry_indices: Sequence[int],
    cfg: dict,
) -> list[Trade]:
    """按给定的入场 bar 逐个跑。同一时间只持一仓：出场后才接受下一次入场。"""
    stop_mult = float(cfg["EXIT_STOP_ATR_MULT"])
    trail_mult = float(cfg["EXIT_TRAIL_ATR_MULT"])
    atr_bars = int(cfg["EXIT_ATR_BARS"])
    # 追踪回看是出场层自己的参数，与入场通道长度分开（见 settings 里那条注释）。
    lookback = int(cfg["EXIT_TRAIL_LOOKBACK_BARS"])
    count = len(daily)
    trades: list[Trade] = []

    cursor = 0
    for signal_index in entry_indices:
        if signal_index < cursor:
            continue  # 还在上一笔持仓里，这个信号丢掉（单仓口径）
        entry_index = signal_index + 1
        atr_at_signal = series.atr[signal_index]
        if atr_at_signal is None or atr_at_signal <= 0 or entry_index >= count:
            continue
        entry_price = daily[entry_index].open
        risk_per_unit = stop_mult * atr_at_signal
        if risk_per_unit <= 0:
            continue
        trail = entry_price - risk_per_unit
        best_high = entry_price
        worst_low = entry_price

        exit_index = count - 1
        exit_price = daily[-1].close
        exit_reason = settings.EXIT_OPEN_AT_END

        index = entry_index
        while index < count:
            # 追踪止损只上移：上沿取「前 lookback 根的收盘」的最高价，不含当前 bar。
            if index >= lookback:
                highest_close = max(series.closes[index - lookback : index])
                atr_now = series.atr[index]
                if atr_now is not None:
                    trail = max(trail, highest_close - trail_mult * atr_now)
            best_high = max(best_high, series.highs[index])
            worst_low = min(worst_low, series.lows[index])
            if series.closes[index] < trail:
                exit_reason = settings.EXIT_TRAIL_STOP
                if index + 1 < count:
                    exit_index = index + 1
                    exit_price = daily[index + 1].open
                else:
                    exit_index = index
                    exit_price = series.closes[index]
                break
            index += 1

        gross_r = (exit_price - entry_price) / risk_per_unit
        trades.append(
            Trade(
                symbol=symbol,
                entry_ms=daily[entry_index].open_time_ms,
                entry_price=entry_price,
                exit_ms=daily[exit_index].open_time_ms,
                exit_price=exit_price,
                r_multiple=net_r(gross_r, entry_price, risk_per_unit),
                mae_r=(entry_price - worst_low) / risk_per_unit,
                mfe_r=(best_high - entry_price) / risk_per_unit,
                exit_reason=exit_reason,
            )
        )
        cursor = exit_index + 1

    return trades


def summarize(
    trades: Sequence[Trade],
    *,
    starting_equity: float = settings.PLAN_EQUITY_USD,
    risk_pct: float = settings.PLAN_RISK_PER_TRADE_PCT,
    cost_pct: float = settings.ROUND_TRIP_COST_PCT,
) -> ReplayStats:
    """按风险预算把 R 流变成权益曲线，再算统计量。

    `expectancy` / `profit_factor` 走 R（与仓位上限无关，纯规则口径）；
    `total_return_pct` / `max_drawdown_pct` 走权益曲线（单笔风险 0.5%、单币上限 10%，
    所以 R 到美元的换算会被上限夹住，这也是要单独看两个口径的原因）。
    """
    if not trades:
        return ReplayStats(
            trades=0,
            win_rate=0.0,
            expectancy=0.0,
            profit_factor=0.0,
            max_drawdown_pct=0.0,
            total_return_pct=0.0,
            net_cost_pp=cost_pct,
        )

    r_values = [trade.r_multiple for trade in trades]
    wins = [value for value in r_values if value > 0]
    losses = [value for value in r_values if value < 0]
    if not losses:
        profit_factor = float("inf") if wins else 0.0
    else:
        profit_factor = sum(wins) / abs(sum(losses))

    equity = starting_equity
    peak = equity
    max_drawdown = 0.0
    for trade in trades:
        # 单笔风险 0.5%：净 R × 风险预算就是权益增量（单币上限在 expected 口径里
        # 不做二次夹，见 summarize 的 docstring）。
        equity += equity * (risk_pct / 100.0) * trade.r_multiple
        peak = max(peak, equity)
        if peak > 0:
            max_drawdown = max(max_drawdown, (peak - equity) / peak * 100.0)

    return ReplayStats(
        trades=len(trades),
        win_rate=len(wins) / len(trades),
        expectancy=fmean(r_values),
        profit_factor=profit_factor,
        max_drawdown_pct=max_drawdown,
        total_return_pct=(equity / starting_equity - 1.0) * 100.0,
        net_cost_pp=cost_pct,
    )


def replay(
    symbol: str,
    daily: Sequence[Candle],
    *,
    starting_equity: float = settings.PLAN_EQUITY_USD,
    params: dict | None = None,
    entry_mode: str = ENTRY_MODE_RULE,
    rng: random.Random | None = None,
    rule_trade_count: int | None = None,
) -> ReplayResult:
    """单币 point-in-time 回放。

    ``entry_mode="random"`` 是第 6.4 节的对照组：随机日期入场，成交量（笔数）与
    同参数下的规则组一致（``rule_trade_count``），止损与追踪规则完全相同。
    """
    cfg = settings.resolve_params(params)
    series = _prepare(daily, cfg)
    if entry_mode == ENTRY_MODE_RULE:
        indices = rule_entry_indices(daily, series, cfg)
    elif entry_mode == ENTRY_MODE_RANDOM:
        count = rule_trade_count
        if count is None:
            count = len(rule_entry_indices(daily, series, cfg))
        indices = random_entry_indices(daily, cfg, count, rng or random.Random(0))
    else:
        raise ValueError(f"unknown entry_mode: {entry_mode!r}")

    trades = _simulate(symbol, daily, series, indices, cfg)
    return ReplayResult(
        symbol=symbol,
        trades=tuple(trades),
        stats=summarize(trades, starting_equity=starting_equity),
        params=cfg,
        rule_version=settings.RULE_VERSION,
    )


def r_std_error(values: Sequence[float]) -> float:
    """R 序列的均值标准误（对照组的置换检验要看的就是这个尺度）。"""
    if len(values) < 2:
        return 0.0
    return pstdev(values) / (len(values) ** 0.5)
