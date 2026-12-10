"""Brando 风格价格行为规则的因果研究与回放（docs/05）。

这不是原帖的逐字翻译，而是一份可证伪的机械解释：

- 水平位由已确认的日线/周线摆动点聚类得到，不读取未来 K 线；
- 收盘确认信号，下一根日线开盘成交；
- 止损在水平线上，目标取建仓时已可见的下一水平位；
- 风险预算沿用 `plan_service`，但回放保留收盘止损导致的跳空超损。

只做现货多头。阻力位做空需要独立的永续资金费、基差和强平口径。
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from heapq import heappop, heappush
from statistics import fmean, median
from typing import Callable, Optional, Sequence

from projects.single_coin_ta.clients.binance import Candle
from projects.single_coin_ta.config import settings
from projects.single_coin_ta.services import indicator_service

RULE_VERSION = "price-action-v0.1"

SUPPORT = "support"
RESISTANCE = "resistance"

SETUP_RESISTANCE_BREAKOUT = "resistance_to_support"
SETUP_RECOVERY = "recovery"

EXIT_STOP_CLOSE = "stop_close"
EXIT_TARGET_CLOSE = "target_close"
EXIT_END = "end"


@dataclass(frozen=True)
class Params:
    atr_bars: int = 14
    pivot_width: int = 3
    daily_lookback_days: int = 365
    weekly_lookback_days: int = 730
    level_tolerance_atr: float = 0.25
    level_tolerance_pct: float = 0.003
    min_level_touches: int = 2
    max_levels: int = 6
    retest_window: int = 20
    retest_tolerance_atr: float = 1.0
    min_stop_atr: float = 0.25
    min_reward_risk: float = 1.5
    extension_lookback: int = 10
    max_extension_atr: float = 4.0
    market_sma_bars: int = 200
    market_slope_bars: int = 20
    risk_pct_full: float = settings.PLAN_RISK_PER_TRADE_PCT
    risk_pct_half: float = settings.PLAN_RISK_PER_TRADE_PCT / 2.0
    max_position_pct: float = settings.PLAN_MAX_POSITION_PCT
    round_trip_cost_pct: float = settings.ROUND_TRIP_COST_PCT


@dataclass(frozen=True)
class PivotEvent:
    confirm_index: int
    pivot_date: date
    price: float
    kind: str
    timeframe: str


@dataclass(frozen=True)
class Level:
    price: float
    touches: int
    support_touches: int
    resistance_touches: int
    last_confirm_index: int
    timeframes: tuple[str, ...]


@dataclass(frozen=True)
class Setup:
    symbol: str
    signal_index: int
    signal_ms: int
    kind: str
    level_price: float
    stop_price: float
    stop_distance_pct: float
    target_price: float
    reward_risk: float
    touches: int
    risk_multiplier: float
    risk_budget_pct: float
    risk_pct: float
    position_pct: float
    market_state: str
    notes: tuple[str, ...]


@dataclass(frozen=True)
class Trade:
    symbol: str
    setup: str
    signal_ms: int
    entry_ms: int
    entry_price: float
    exit_ms: int
    exit_price: float
    stop_price: float
    target_price: float
    risk_pct: float
    gross_return_pct: float
    net_return_pct: float
    r_multiple: float
    equity_return_pct: float
    exit_reason: str
    holding_days: int


@dataclass(frozen=True)
class TradeCandidate:
    setup: Setup
    trade: Trade


@dataclass(frozen=True)
class Summary:
    trades: int
    wins: int
    win_rate: float
    expectancy_r: float
    profit_factor: float
    total_r: float
    max_drawdown_r: float
    avg_holding_days: float
    net_return_pct: float
    by_year: tuple[tuple[int, int, float], ...]


def _day(candle: Candle) -> date:
    return datetime.fromtimestamp(candle.open_time_ms / 1000, tz=timezone.utc).date()


def _tol(price: float, atr: float, params: Params) -> float:
    return max(price * params.level_tolerance_pct, atr * params.level_tolerance_atr)


def _btc_index_by_day(btc: Sequence[Candle]) -> dict[date, int]:
    """BTC 日线按 UTC 日期建索引，避免拿两个币的列表下标硬对齐。"""
    return {_day(candle): index for index, candle in enumerate(btc)}


def _market_sma_series(
    btc: Sequence[Candle], params: Params
) -> list[Optional[float]]:
    return indicator_service.sma_series(
        [candle.close for candle in btc], params.market_sma_bars
    )


def pivot_candidates(
    candles: Sequence[Candle], *, left: int, right: int
) -> list[tuple[int, float, str]]:
    """局部摆动点；`confirm_index` 是右宽走完后的下标。"""
    if left < 1 or right < 1 or len(candles) < left + right + 1:
        return []
    found: list[tuple[int, float, str]] = []
    last_high: Optional[tuple[int, float]] = None
    last_low: Optional[tuple[int, float]] = None
    for index in range(left, len(candles) - right):
        high = candles[index].high
        low = candles[index].low
        if high >= max(c.high for c in candles[index - left : index]) and high >= max(
            c.high for c in candles[index + 1 : index + right + 1]
        ):
            # 同一横盘平台会连续产生等值高点，只保留第一根，避免虚增触碰次数。
            if not (
                last_high
                and index - last_high[0] <= right
                and abs(high - last_high[1]) <= max(high, last_high[1]) * 1e-12
            ):
                found.append((index, high, RESISTANCE))
                last_high = (index, high)
        if low <= min(c.low for c in candles[index - left : index]) and low <= min(
            c.low for c in candles[index + 1 : index + right + 1]
        ):
            if not (
                last_low
                and index - last_low[0] <= right
                and abs(low - last_low[1]) <= max(low, last_low[1]) * 1e-12
            ):
                found.append((index, low, SUPPORT))
                last_low = (index, low)
    return found


def _complete_weeks(daily: Sequence[Candle]) -> list[Candle]:
    """按完整自然周聚合。最后一组未到周日时整组丢弃。"""
    grouped: list[list[Candle]] = []
    keys: list[tuple[int, int]] = []
    for candle in daily:
        day = _day(candle)
        key = (day.isocalendar().year, day.isocalendar().week)
        if not keys or keys[-1] != key:
            keys.append(key)
            grouped.append([])
        grouped[-1].append(candle)
    if grouped and _day(grouped[-1][-1]).isoweekday() != 7:
        grouped.pop()
        keys.pop()

    weekly: list[Candle] = []
    for group in grouped:
        start = group[0]
        weekly.append(
            Candle(
                open_time_ms=start.open_time_ms,
                open=start.open,
                high=max(c.high for c in group),
                low=min(c.low for c in group),
                close=group[-1].close,
                volume=sum(c.volume for c in group),
                quote_volume=sum(c.quote_volume for c in group),
            )
        )
    return weekly


def prepare_pivots(daily: Sequence[Candle], params: Params) -> list[PivotEvent]:
    """一次性准备因果摆动点事件；事件到 `confirm_index` 才对决策可见。"""
    events: list[PivotEvent] = []
    for index, price, kind in pivot_candidates(
        daily, left=params.pivot_width, right=params.pivot_width
    ):
        events.append(
            PivotEvent(
                confirm_index=index + params.pivot_width,
                pivot_date=_day(daily[index]),
                price=price,
                kind=kind,
                timeframe="daily",
            )
        )

    weekly = _complete_weeks(daily)
    day_dates = [_day(c) for c in daily]
    for week_index, price, kind in pivot_candidates(
        weekly, left=params.pivot_width, right=params.pivot_width
    ):
        confirmation_week = week_index + params.pivot_width
        week_end = _day(weekly[confirmation_week]) + timedelta(days=6)
        confirm_index = bisect_left(day_dates, week_end + timedelta(days=1))
        if confirm_index >= len(daily):
            continue
        events.append(
            PivotEvent(
                confirm_index=confirm_index,
                pivot_date=_day(weekly[week_index]) + timedelta(days=6),
                price=price,
                kind=kind,
                timeframe="weekly",
            )
        )
    events.sort(key=lambda event: (event.confirm_index, event.price, event.kind))
    return events


def active_levels(
    daily: Sequence[Candle],
    signal_index: int,
    atr: float,
    pivots: Sequence[PivotEvent],
    params: Params,
) -> list[Level]:
    """第 `signal_index` 根收盘时可见的水平位。"""
    if signal_index < 0 or atr <= 0:
        return []
    current_day = _day(daily[signal_index])
    visible = [
        event
        for event in pivots
        if event.confirm_index <= signal_index
        and (
            (
                event.timeframe == "daily"
                and (current_day - event.pivot_date).days <= params.daily_lookback_days
            )
            or (
                event.timeframe == "weekly"
                and (current_day - event.pivot_date).days <= params.weekly_lookback_days
            )
        )
    ]
    if not visible:
        return []

    price_order = sorted(
        range(len(visible)), key=lambda index: visible[index].price
    )
    prices = [visible[index].price for index in price_order]
    original_order = {
        sorted_index: original_index
        for sorted_index, original_index in enumerate(price_order)
    }
    left_bounds: list[int] = []
    right_bounds: list[int] = []
    for event in (visible[index] for index in price_order):
        tolerance = _tol(event.price, atr, params)
        left_bounds.append(bisect_left(prices, event.price - tolerance))
        right_bounds.append(bisect_right(prices, event.price + tolerance))

    # Fenwick tree counts the visible events that have not yet been assigned.
    # The heap keeps each anchor's last known neighbourhood size; sizes only
    # shrink, so stale entries are corrected lazily when they reach the top.
    counts = [0] * (len(visible) + 1)
    for position in range(len(visible)):
        cursor = position + 1
        while cursor < len(counts):
            counts[cursor] += 1
            cursor += cursor & -cursor

    def alive_in(left: int, right: int) -> int:
        total = 0
        cursor = right
        while cursor:
            total += counts[cursor]
            cursor -= cursor & -cursor
        cursor = left
        while cursor:
            total -= counts[cursor]
            cursor -= cursor & -cursor
        return total

    alive = [True] * len(visible)
    remaining = len(visible)
    heap: list[tuple[int, int, int, int]] = []
    for position, event in enumerate(visible):
        sorted_index = price_order.index(position)
        initial = right_bounds[sorted_index] - left_bounds[sorted_index]
        heappush(
            heap,
            (-initial, -event.confirm_index, original_order[sorted_index], sorted_index),
        )

    levels: list[Level] = []
    while remaining:
        while heap:
            negative_count, negative_confirm, original, sorted_index = heap[0]
            if not alive[original]:
                heappop(heap)
                continue
            current_count = alive_in(
                left_bounds[sorted_index], right_bounds[sorted_index]
            )
            if current_count != -negative_count:
                heappop(heap)
                heappush(
                    heap,
                    (
                        -current_count,
                        negative_confirm,
                        original,
                        sorted_index,
                    ),
                )
                continue
            break
        if not heap:
            break

        _, _, _, best_sorted_index = heappop(heap)
        best_anchor = visible[original_order[best_sorted_index]]
        best_group = [
            visible[price_order[position]]
            for position in range(
                left_bounds[best_sorted_index], right_bounds[best_sorted_index]
            )
            if alive[price_order[position]]
        ]
        for position in range(
            left_bounds[best_sorted_index], right_bounds[best_sorted_index]
        ):
            original = price_order[position]
            if not alive[original]:
                continue
            alive[original] = False
            remaining -= 1
            cursor = position + 1
            while cursor < len(counts):
                counts[cursor] -= 1
                cursor += cursor & -cursor

        if len(best_group) >= params.min_level_touches:
            levels.append(
                Level(
                    price=best_anchor.price,
                    touches=len(best_group),
                    support_touches=sum(event.kind == SUPPORT for event in best_group),
                    resistance_touches=sum(event.kind == RESISTANCE for event in best_group),
                    last_confirm_index=max(event.confirm_index for event in best_group),
                    timeframes=tuple(sorted({event.timeframe for event in best_group})),
                )
            )

    levels.sort(
        key=lambda level: (level.touches, level.last_confirm_index, "weekly" in level.timeframes),
        reverse=True,
    )
    return levels[: params.max_levels]


def _nearest_target(
    levels: Sequence[Level],
    reference_price: float,
    stop_price: float,
    params: Params,
) -> Optional[tuple[float, float]]:
    risk = reference_price - stop_price
    if risk <= 0:
        return None
    minimum = reference_price + params.min_reward_risk * risk
    candidates = [
        level
        for level in levels
        if level.price >= minimum and level.resistance_touches > 0
    ]
    if not candidates:
        return None
    target = min(candidates, key=lambda level: level.price)
    return target.price, (target.price - reference_price) / risk


def _breakout_index(
    candles: Sequence[Candle],
    signal_index: int,
    level: Level,
    tolerance: float,
    params: Params,
) -> Optional[int]:
    start = max(1, signal_index - params.retest_window)
    for index in range(signal_index - 1, start - 1, -1):
        if candles[index].close > level.price and candles[index - 1].close <= level.price:
            if all(
                candle.close >= level.price - tolerance
                for candle in candles[index + 1 : signal_index]
            ):
                return index
    return None


def detect_setup(
    symbol: str,
    candles: Sequence[Candle],
    signal_index: int,
    levels: Sequence[Level],
    atr: float,
    risk_multiplier: float,
    market_state: str,
    params: Params,
) -> Optional[Setup]:
    """收盘后的价格行为信号；不负责 BTC 过滤，调用方传入风险乘数。"""
    if signal_index <= 0 or signal_index >= len(candles) or atr <= 0:
        return None
    if risk_multiplier <= 0:
        return None
    current = candles[signal_index]
    candidates: list[Setup] = []

    for level in levels:
        stop_distance = current.close - level.price
        if stop_distance < atr * params.min_stop_atr:
            continue
        target = _nearest_target(levels, current.close, level.price, params)
        if target is None:
            continue
        target_price, reward_risk = target
        tolerance = _tol(level.price, atr, params)

        kind: Optional[str] = None
        notes: list[str] = []
        if level.resistance_touches >= params.min_level_touches:
            breakout = _breakout_index(
                candles, signal_index, level, tolerance, params
            )
            if (
                breakout is not None
                and current.low <= level.price + atr * params.retest_tolerance_atr
                and current.close >= level.price
            ):
                kind = SETUP_RESISTANCE_BREAKOUT
                notes.append(f"第 {breakout + 1} 根收盘突破，当前回踩守住")

        if kind is None and level.support_touches >= params.min_level_touches:
            if (
                candles[signal_index - 1].close < level.price
                and current.close > level.price
            ):
                kind = SETUP_RECOVERY
                notes.append("前一收盘在线下，当前收盘收复")

        if kind is None:
            continue
        risk_budget_pct = (
            params.risk_pct_full
            if risk_multiplier >= 1.0
            else params.risk_pct_half
        )
        stop_distance_pct = stop_distance / current.close * 100.0
        raw_position_pct = risk_budget_pct * 100.0 / stop_distance_pct
        position_pct = min(params.max_position_pct, raw_position_pct)
        risk_pct = position_pct * stop_distance_pct / 100.0
        candidates.append(
            Setup(
                symbol=symbol,
                signal_index=signal_index,
                signal_ms=current.open_time_ms,
                kind=kind,
                level_price=level.price,
                stop_price=level.price,
                stop_distance_pct=stop_distance_pct,
                target_price=target_price,
                reward_risk=reward_risk,
                touches=level.touches,
                risk_multiplier=risk_multiplier,
                risk_budget_pct=risk_budget_pct,
                risk_pct=risk_pct,
                position_pct=position_pct,
                market_state=market_state,
                notes=tuple(notes),
            )
        )

    if not candidates:
        return None
    return max(candidates, key=lambda setup: (setup.touches, setup.reward_risk))


def market_risk_multiplier(
    btc: Sequence[Candle],
    btc_index: Optional[int],
    symbol_atr: float,
    symbol_candles: Sequence[Candle],
    symbol_index: int,
    params: Params,
    market_sma: Optional[Sequence[Optional[float]]] = None,
) -> tuple[float, str]:
    """用与标的同一 UTC 交易日的 BTC 已收盘日线判定市场环境。"""
    minimum_index = params.market_sma_bars + params.market_slope_bars - 2
    if btc_index is None or btc_index < 0:
        return 0.0, "BTC同日数据缺失"
    if btc_index < minimum_index:
        return 0.0, "BTC历史不足"
    sma = market_sma or _market_sma_series(btc, params)
    latest = sma[btc_index]
    earlier = sma[btc_index - params.market_slope_bars]
    if latest is None or earlier is None or btc[btc_index].close < latest:
        return 0.0, "BTC在200日线下"
    multiplier = 1.0 if latest >= earlier else 0.5
    state = "BTC趋势向上" if multiplier == 1.0 else "BTC趋势走平/转弱"
    if symbol_atr > 0 and symbol_index >= params.extension_lookback - 1:
        recent_low = min(
            candle.low
            for candle in symbol_candles[
                symbol_index - params.extension_lookback + 1 : symbol_index + 1
            ]
        )
        extension = (symbol_candles[symbol_index].close - recent_low) / symbol_atr
        if extension > params.max_extension_atr:
            multiplier = min(multiplier, 0.5)
            state += f"，标的已延伸 {extension:.1f} ATR"
    return multiplier, state


def evaluate_at(
    symbol: str,
    candles: Sequence[Candle],
    btc: Sequence[Candle],
    signal_index: int,
    pivots: Optional[Sequence[PivotEvent]] = None,
    params: Optional[Params] = None,
) -> tuple[Optional[Setup], list[Level]]:
    params = params or Params()
    atr_series = indicator_service.atr_series(candles, params.atr_bars)
    atr = atr_series[signal_index] if signal_index < len(atr_series) else None
    if atr is None:
        return None, []
    pivots = pivots or prepare_pivots(candles, params)
    levels = active_levels(candles, signal_index, atr, pivots, params)
    btc_indices = _btc_index_by_day(btc)
    btc_index = btc_indices.get(_day(candles[signal_index]))
    multiplier, market_state = market_risk_multiplier(
        btc,
        btc_index,
        atr,
        candles,
        signal_index,
        params,
        _market_sma_series(btc, params),
    )
    setup = detect_setup(
        symbol,
        candles,
        signal_index,
        levels,
        atr,
        multiplier,
        market_state,
        params,
    )
    return setup, levels


def _trade_from_setup(
    symbol: str,
    candles: Sequence[Candle],
    setup: Setup,
    params: Params,
) -> Optional[Trade]:
    entry_index = setup.signal_index + 1
    if entry_index >= len(candles):
        return None
    entry = candles[entry_index].open
    if not (setup.stop_price < entry < setup.target_price):
        return None

    exit_index: Optional[int] = None
    exit_price = 0.0
    exit_reason = EXIT_END
    cursor = entry_index
    while cursor < len(candles):
        candle = candles[cursor]
        if candle.close < setup.stop_price:
            if cursor + 1 < len(candles):
                exit_index = cursor + 1
                exit_price = candles[exit_index].open
                exit_reason = EXIT_STOP_CLOSE
            else:
                exit_index = cursor
                exit_price = candle.close
            break
        if candle.close >= setup.target_price:
            if cursor + 1 < len(candles):
                exit_index = cursor + 1
                exit_price = candles[exit_index].open
                exit_reason = EXIT_TARGET_CLOSE
            else:
                exit_index = cursor
                exit_price = candle.close
            break
        cursor += 1
    if exit_index is None:
        exit_index = len(candles) - 1
        exit_price = candles[exit_index].close

    risk_per_unit = entry - setup.stop_price
    gross_return = (exit_price - entry) / entry
    net_return = gross_return - params.round_trip_cost_pct / 100.0
    r_multiple = net_return * entry / risk_per_unit
    stop_distance_pct = (entry - setup.stop_price) / entry * 100.0
    position_pct = min(
        params.max_position_pct,
        setup.risk_budget_pct * 100.0 / stop_distance_pct,
    )
    risk_pct = position_pct * stop_distance_pct / 100.0
    return Trade(
        symbol=symbol,
        setup=setup.kind,
        signal_ms=setup.signal_ms,
        entry_ms=candles[entry_index].open_time_ms,
        entry_price=entry,
        exit_ms=candles[exit_index].open_time_ms,
        exit_price=exit_price,
        stop_price=setup.stop_price,
        target_price=setup.target_price,
        risk_pct=risk_pct,
        gross_return_pct=gross_return * 100.0,
        net_return_pct=net_return * 100.0,
        r_multiple=r_multiple,
        equity_return_pct=r_multiple * risk_pct,
        exit_reason=exit_reason,
        holding_days=max(1, (exit_index - entry_index) + 1),
    )


def candidate_trades(
    symbol: str,
    candles: Sequence[Candle],
    btc: Sequence[Candle],
    *,
    params: Optional[Params] = None,
    start_index: int = 0,
    pivots: Optional[Sequence[PivotEvent]] = None,
    use_market_filter: bool = True,
    level_provider: Optional[Callable[..., list[Level]]] = None,
) -> list[TradeCandidate]:
    """所有收盘信号的候选交易，不处理单币或组合的持仓互斥。"""
    params = params or Params()
    if len(candles) < 10:
        return []
    atr_series = indicator_service.atr_series(candles, params.atr_bars)
    pivots = (
        prepare_pivots(candles, params) if pivots is None else list(pivots)
    )
    if use_market_filter:
        if len(btc) < params.market_sma_bars + 2:
            return []
        btc_indices = _btc_index_by_day(btc)
        btc_sma = _market_sma_series(btc, params)
    else:
        btc_indices = {}
        btc_sma = []
    candidates: list[TradeCandidate] = []
    index = max(1, start_index, params.atr_bars + 1)

    while index < len(candles) - 1:
        atr = atr_series[index]
        if atr is None:
            index += 1
            continue
        levels = (level_provider or active_levels)(
            candles, index, atr, pivots, params
        )
        if use_market_filter:
            btc_index = btc_indices.get(_day(candles[index]))
            multiplier, market_state = market_risk_multiplier(
                btc,
                btc_index,
                atr,
                candles,
                index,
                params,
                btc_sma,
            )
        else:
            multiplier, market_state = 1.0, "未启用BTC过滤"
        setup = detect_setup(
            symbol,
            candles,
            index,
            levels,
            atr,
            multiplier,
            market_state,
            params,
        )
        if setup is None:
            index += 1
            continue
        trade = _trade_from_setup(symbol, candles, setup, params)
        if trade is not None:
            candidates.append(TradeCandidate(setup=setup, trade=trade))
        index += 1
    return candidates


def simulate_symbol(
    symbol: str,
    candles: Sequence[Candle],
    btc: Sequence[Candle],
    *,
    params: Optional[Params] = None,
    start_index: int = 0,
    pivots: Optional[Sequence[PivotEvent]] = None,
    use_market_filter: bool = True,
    level_provider: Optional[Callable[..., list[Level]]] = None,
) -> list[Trade]:
    """单币、一次一仓的因果回放。"""
    trades: list[Trade] = []
    last_exit_ms: Optional[int] = None
    for candidate in candidate_trades(
        symbol,
        candles,
        btc,
        params=params,
        start_index=start_index,
        pivots=pivots,
        use_market_filter=use_market_filter,
        level_provider=level_provider,
    ):
        trade = candidate.trade
        if last_exit_ms is not None and trade.entry_ms <= last_exit_ms:
            continue
        trades.append(trade)
        last_exit_ms = trade.exit_ms
    return trades


def simulate_portfolio(
    panel: dict[str, Sequence[Candle]],
    btc: Sequence[Candle],
    *,
    params: Optional[Params] = None,
    max_positions: int = settings.PLAN_MAX_POSITIONS,
    pivots_by_symbol: Optional[dict[str, Sequence[PivotEvent]]] = None,
    use_market_filter: bool = True,
    level_provider: Optional[Callable[..., list[Level]]] = None,
) -> list[Trade]:
    """多币共用一个仓位池；同日信号按可见的触碰数和赔率排序。"""
    if max_positions < 1:
        return []
    params = params or Params()
    candidates: list[TradeCandidate] = []
    for symbol in sorted(panel):
        candidates.extend(
            candidate_trades(
                symbol,
                panel[symbol],
                btc,
                params=params,
                pivots=(pivots_by_symbol or {}).get(symbol),
                use_market_filter=use_market_filter,
                level_provider=level_provider,
            )
        )
    candidates.sort(key=lambda item: item.trade.entry_ms)

    active: dict[str, Trade] = {}
    trades: list[Trade] = []
    cursor = 0
    while cursor < len(candidates):
        entry_ms = candidates[cursor].trade.entry_ms
        for symbol in [
            symbol
            for symbol, trade in active.items()
            if trade.exit_ms <= entry_ms
        ]:
            trades.append(active.pop(symbol))

        end = cursor
        while end < len(candidates) and candidates[end].trade.entry_ms == entry_ms:
            end += 1
        group = [
            item
            for item in candidates[cursor:end]
            if item.trade.symbol not in active
        ]
        slots = max_positions - len(active)
        group.sort(
            key=lambda item: (
                -item.setup.touches,
                -item.setup.reward_risk,
                item.trade.symbol,
            )
        )
        for item in group[:slots]:
            active[item.trade.symbol] = item.trade
        cursor = end

    trades.extend(active.values())
    return trades


def summarize(trades: Sequence[Trade]) -> Summary:
    if not trades:
        return Summary(0, 0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, ())
    ordered = sorted(trades, key=lambda trade: trade.exit_ms)
    wins = sum(trade.r_multiple > 0 for trade in ordered)
    positives = sum(trade.r_multiple for trade in ordered if trade.r_multiple > 0)
    negatives = -sum(trade.r_multiple for trade in ordered if trade.r_multiple < 0)
    cumulative = 0.0
    peak = 0.0
    max_drawdown = 0.0
    for trade in ordered:
        cumulative += trade.r_multiple
        peak = max(peak, cumulative)
        max_drawdown = max(max_drawdown, peak - cumulative)
    years: dict[int, list[float]] = {}
    for trade in ordered:
        year = datetime.fromtimestamp(trade.exit_ms / 1000, tz=timezone.utc).year
        years.setdefault(year, []).append(trade.r_multiple)
    by_year = tuple(
        (year, len(values), fmean(values)) for year, values in sorted(years.items())
    )
    return Summary(
        trades=len(ordered),
        wins=wins,
        win_rate=wins / len(ordered) * 100.0,
        expectancy_r=fmean(trade.r_multiple for trade in ordered),
        profit_factor=(positives / negatives) if negatives else float("inf"),
        total_r=sum(trade.r_multiple for trade in ordered),
        max_drawdown_r=max_drawdown,
        avg_holding_days=fmean(trade.holding_days for trade in ordered),
        net_return_pct=sum(trade.equity_return_pct for trade in ordered),
        by_year=by_year,
    )


def analyze_latest(
    symbol: str,
    candles: Sequence[Candle],
    btc: Sequence[Candle],
    *,
    params: Optional[Params] = None,
) -> tuple[Optional[Setup], list[Level], float]:
    params = params or Params()
    if not candles:
        return None, [], 0.0
    setup, levels = evaluate_at(
        symbol, candles, btc, len(candles) - 1, params=params
    )
    atr = indicator_service.atr(candles, params.atr_bars) or 0.0
    return setup, levels, atr

