"""Brando 价格行为 v0.2：独立防守事件水平位。

除水平位触碰计数外，其余规则完全复用 v0.1。这个模块只替换：

- 相邻、未离开价格区间内的摆动点不再重复计数；
- 同一水平位必须在不同时间、经过至少 `1 ATR` 价格离开后再次防守；
- 相关方向至少两次独立防守才可触发信号。

现货只做多。规则与验证口径见 `docs/06-价格行为策略-v0.2.md`。
"""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass, replace
from typing import Optional, Sequence

from projects.single_coin_ta.clients.binance import Candle
from projects.single_coin_ta.config import settings
from projects.single_coin_ta.services import indicator_service
from projects.single_coin_ta.services import price_action_service as v1


RULE_VERSION = "price-action-v0.2"


@dataclass(frozen=True)
class Params(v1.Params):
    defense_spacing_days: int = 7
    defense_departure_atr: float = 1.0
    min_distinct_defenses: int = 2


def _visible_pivots(
    daily: Sequence[Candle],
    signal_index: int,
    pivots: Sequence[v1.PivotEvent],
    params: Params,
) -> list[v1.PivotEvent]:
    current_day = v1._day(daily[signal_index])
    return [
        event
        for event in pivots
        if event.confirm_index <= signal_index
        and (
            (
                event.timeframe == "daily"
                and (current_day - event.pivot_date).days
                <= params.daily_lookback_days
            )
            or (
                event.timeframe == "weekly"
                and (current_day - event.pivot_date).days
                <= params.weekly_lookback_days
            )
        )
    ]


def _price_departed(
    daily: Sequence[Candle],
    day_dates: Sequence,
    start_date,
    end_date,
    level_price: float,
    atr: float,
    params: Params,
) -> bool:
    """两次防守之间，价格是否离开水平位至少固定 ATR 距离。"""
    required = atr * params.defense_departure_atr
    if required <= 0:
        return True
    start = bisect_right(day_dates, start_date)
    end = bisect_right(day_dates, end_date)
    for index in range(start, end):
        candle = daily[index]
        if (
            candle.high - level_price >= required
            or level_price - candle.low >= required
        ):
            return True
    return False


def distinct_defenses(
    daily: Sequence[Candle],
    signal_index: int,
    visible_pivots: Sequence[v1.PivotEvent],
    level_price: float,
    atr: float,
    kind: str,
    params: Params,
    day_dates: Optional[Sequence] = None,
) -> int:
    """计算某一方向在水平位上的独立防守事件数量。"""
    tolerance = v1._tol(level_price, atr, params)
    events = [
        event
        for event in visible_pivots
        if event.kind == kind
        and abs(event.price - level_price) <= tolerance
    ]
    events.sort(key=lambda event: (event.pivot_date, event.confirm_index))

    if day_dates is None:
        day_dates = [v1._day(candle) for candle in daily]
    count = 0
    last: Optional[v1.PivotEvent] = None
    for event in events:
        if last is None:
            count = 1
            last = event
            continue
        if (event.pivot_date - last.pivot_date).days < params.defense_spacing_days:
            continue
        if not _price_departed(
            daily,
            day_dates,
            last.pivot_date,
            event.pivot_date,
            level_price,
            atr,
            params,
        ):
            continue
        count += 1
        last = event
    return count


def active_levels(
    daily: Sequence[Candle],
    signal_index: int,
    atr: float,
    pivots: Sequence[v1.PivotEvent],
    params: Optional[Params] = None,
    day_dates: Optional[Sequence] = None,
) -> list[v1.Level]:
    """用独立防守次数替换 v0.1 的原始摆动点触碰次数。"""
    params = params or Params()
    if signal_index < 0 or signal_index >= len(daily) or atr <= 0:
        return []
    raw_levels = v1.active_levels(
        daily, signal_index, atr, pivots, params
    )
    if not raw_levels:
        return []
    visible = _visible_pivots(daily, signal_index, pivots, params)
    if day_dates is None:
        day_dates = [v1._day(candle) for candle in daily]
    defended: list[v1.Level] = []
    for level in raw_levels:
        support = distinct_defenses(
            daily,
            signal_index,
            visible,
            level.price,
            atr,
            v1.SUPPORT,
            params,
            day_dates,
        )
        resistance = distinct_defenses(
            daily,
            signal_index,
            visible,
            level.price,
            atr,
            v1.RESISTANCE,
            params,
            day_dates,
        )
        if max(support, resistance) < params.min_distinct_defenses:
            continue
        defended.append(
            replace(
                level,
                touches=support + resistance,
                support_touches=support,
                resistance_touches=resistance,
            )
        )
    defended.sort(
        key=lambda level: (
            level.touches,
            level.last_confirm_index,
            "weekly" in level.timeframes,
        ),
        reverse=True,
    )
    return defended[: params.max_levels]


class CachedLevelProvider:
    """在一次回放内复用每个币的 UTC 日期序列，不改变规则计算。"""

    def __init__(self) -> None:
        self._day_dates: dict[int, tuple] = {}

    def __call__(
        self,
        daily: Sequence[Candle],
        signal_index: int,
        atr: float,
        pivots: Sequence[v1.PivotEvent],
        params: v1.Params,
    ) -> list[v1.Level]:
        key = id(daily)
        day_dates = self._day_dates.get(key)
        if day_dates is None:
            day_dates = tuple(v1._day(candle) for candle in daily)
            self._day_dates[key] = day_dates
        return active_levels(
            daily,
            signal_index,
            atr,
            pivots,
            params,
            day_dates,
        )


def evaluate_at(
    symbol: str,
    candles: Sequence[Candle],
    btc: Sequence[Candle],
    signal_index: int,
    *,
    params: Optional[Params] = None,
) -> tuple[Optional[v1.Setup], list[v1.Level]]:
    params = params or Params()
    atr_series = indicator_service.atr_series(candles, params.atr_bars)
    if signal_index < 0 or signal_index >= len(candles):
        return None, []
    atr = (
        atr_series[signal_index]
        if signal_index < len(atr_series)
        else None
    )
    if atr is None:
        return None, []
    pivots = v1.prepare_pivots(candles, params)
    levels = active_levels(candles, signal_index, atr, pivots, params)
    btc_indices = v1._btc_index_by_day(btc)
    btc_index = btc_indices.get(v1._day(candles[signal_index]))
    multiplier, market_state = v1.market_risk_multiplier(
        btc,
        btc_index,
        atr,
        candles,
        signal_index,
        params,
    )
    setup = v1.detect_setup(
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


def analyze_latest(
    symbol: str,
    candles: Sequence[Candle],
    btc: Sequence[Candle],
    *,
    params: Optional[Params] = None,
) -> tuple[Optional[v1.Setup], list[v1.Level], float]:
    params = params or Params()
    if not candles:
        return None, [], 0.0
    setup, levels = evaluate_at(
        symbol, candles, btc, len(candles) - 1, params=params
    )
    atr = indicator_service.atr(candles, params.atr_bars) or 0.0
    return setup, levels, atr


def simulate_symbol(
    symbol: str,
    candles: Sequence[Candle],
    btc: Sequence[Candle],
    *,
    params: Optional[Params] = None,
    start_index: int = 0,
    pivots: Optional[Sequence[v1.PivotEvent]] = None,
    use_market_filter: bool = True,
) -> list[v1.Trade]:
    return v1.simulate_symbol(
        symbol,
        candles,
        btc,
        params=params or Params(),
        start_index=start_index,
        pivots=pivots,
        use_market_filter=use_market_filter,
        level_provider=CachedLevelProvider(),
    )


def simulate_portfolio(
    panel: dict[str, Sequence[Candle]],
    btc: Sequence[Candle],
    *,
    params: Optional[Params] = None,
    max_positions: int = settings.PLAN_MAX_POSITIONS,
    pivots_by_symbol: Optional[
        dict[str, Sequence[v1.PivotEvent]]
    ] = None,
    use_market_filter: bool = True,
) -> list[v1.Trade]:
    return v1.simulate_portfolio(
        panel,
        btc,
        params=params or Params(),
        max_positions=max_positions,
        pivots_by_symbol=pivots_by_symbol,
        use_market_filter=use_market_filter,
        level_provider=CachedLevelProvider(),
    )
