"""指标计算。

设计约定：**裁剪未收盘 K 线这件事只做一次**，由 `closed_candles()` 负责。
下面的指标函数收的都是已经裁好的序列，所以可以放心地反复调用、方便单测。

时间口径统一按 UTC 整点，且只使用完整小时——Binance 返回的最后一根 K 线是
当前还没走完的小时，把它算进去会把 RVOL 和涨幅都带偏。
"""

from __future__ import annotations

from dataclasses import dataclass
from statistics import median
from typing import Sequence

from crypto_core.indicators import (
    InsufficientHistory,
    quote_volume_24h as _core_quote_volume_24h,
    relative_strength_pp,
    rolling_change_pct as _core_rolling_change_pct,
    rvol50 as _core_rvol50,
    upper_shadow_ratio,
)
from crypto_core.models import (
    HOUR_MS,
    Candle,
    closed_candles,
    closes_of,
    volumes_of,
)
from projects.momentum_scanner.config import settings

DIST_UPPER_SHADOW = "上影"
DIST_VOLUME_STALL = "爆量滞涨"
DIST_FAKE_BREAKOUT = "假突破"
DIST_BUY_DIVERGENCE = "现货买盘背离"


def rolling_change_pct(
    closes: Sequence[float], window_hours: int = settings.ROLLING_WINDOW_HOURS
) -> float:
    return _core_rolling_change_pct(closes, window_hours=window_hours)


def rvol50(
    volumes: Sequence[float],
    basis: str = settings.RVOL_BASIS,
    window: int = settings.RVOL_WINDOW,
    window_hours: int = settings.ROLLING_WINDOW_HOURS,
) -> float:
    return _core_rvol50(volumes, basis=basis, window=window, window_hours=window_hours)


def quote_volume_24h(
    volumes: Sequence[float], window_hours: int = settings.ROLLING_WINDOW_HOURS
) -> float:
    return _core_quote_volume_24h(volumes, window_hours=window_hours)


def distribution_signals(
    closed: Sequence[Candle],
    window_hours: int = settings.ROLLING_WINDOW_HOURS,
) -> list[str]:
    """入参必须是已经裁好的完整小时 K 线。命中 >= 2 项即触发 VETO_DISTRIBUTION。

    四项都围绕「拉高出货」这一个意思来定义，刻意收紧：动量榜上全是正在拉升的
    币，如果「收阴」「有上影」就算派发，规则会把整张表全否掉，等于没有规则。
    """
    if len(closed) < window_hours * 2:
        return []

    recent = list(closed[-window_hours:])
    prior = list(closed[-2 * window_hours : -window_hours])
    hits: list[str] = []

    # 上影：创出新高后又被砸回来，留下长上影 —— 这才是「有人在高位卖」。
    long_wick_sell = sum(
        1
        for prev, cur in zip(recent, recent[1:])
        if cur.high > prev.high
        and upper_shadow_ratio(cur) >= settings.UPPER_SHADOW_RATIO_THRESHOLD
    )
    if long_wick_sell >= settings.UPPER_SHADOW_MIN_HITS:
        hits.append(DIST_UPPER_SHADOW)

    # 爆量滞涨：相对**当前这波行情自己**明显放量，却冲不上去、还收阴。
    #
    # 基线刻意不用「前一天的小时均量」：行情一旦持续拉升，最近 24 小时的每一
    # 小时都是前一天的十几倍，那样「放量」会恒成立，规则退化成「横盘或收阴即
    # 出货」，把整张动量榜全否掉。
    typical_hour_volume = median([c.quote_volume for c in recent]) if recent else 0.0
    if typical_hour_volume > 0:
        stalled = sum(
            1
            for prev, cur in zip(recent, recent[1:])
            if cur.quote_volume >= settings.VOLUME_STALL_RATIO_THRESHOLD * typical_hour_volume
            and cur.high <= prev.high
            and cur.close < cur.open
        )
        if stalled >= settings.VOLUME_STALL_MIN_HITS:
            hits.append(DIST_VOLUME_STALL)

    prior_high = max(c.high for c in prior)
    broke_out = any(c.high > prior_high for c in recent)
    if broke_out and recent[-1].close < prior_high:
        hits.append(DIST_FAKE_BREAKOUT)

    if broke_out:
        recent_volume = sum(c.quote_volume for c in recent)
        prior_volume = sum(c.quote_volume for c in prior)
        if prior_volume > 0 and recent_volume < prior_volume:
            hits.append(DIST_BUY_DIVERGENCE)

    return hits


# --------------------------------------------------------------------------
# 盘口（一票否决第 3 条）
# --------------------------------------------------------------------------


def bid_ask_spread_pct(best_bid: float, best_ask: float) -> float:
    if not (best_bid > 0 and best_ask > 0 and best_ask >= best_bid):
        raise ValueError("invalid top of book")
    mid = (best_bid + best_ask) / 2.0
    return (best_ask - best_bid) / mid


def slippage_pct(
    asks: Sequence[Sequence[float]],
    bids: Sequence[Sequence[float]],
    notional_usd: float,
) -> float:
    """按计划仓位规模吃掉盘口，估算买单的相对冲击成本。

    口径：以中间价为基准，市价买满计划仓位后的成交均价相对中间价偏高多少。
    盘口吃不下计划仓位时返回 inf —— 这正是第 3 条要否决的「盘口太薄」。
    """
    if not asks or not bids:
        raise ValueError("empty order book")
    mid = (float(asks[0][0]) + float(bids[0][0])) / 2.0
    if mid <= 0:
        raise ValueError("invalid mid price")
    try:
        buy_price = _average_fill_price(asks, notional_usd)
    except ValueError:
        return float("inf")
    return (buy_price - mid) / mid


def _average_fill_price(levels: Sequence[Sequence[float]], notional_usd: float) -> float:
    remaining = notional_usd
    spent = 0.0
    quantity = 0.0
    for level in levels:
        price = float(level[0])
        if price <= 0:
            continue
        available = float(level[1]) * price
        if available <= 0:
            continue
        take = min(available, remaining)
        spent += take
        quantity += take / price
        remaining -= take
        if remaining <= 0:
            break
    if quantity <= 0 or remaining > 0:
        raise ValueError("order book too thin for planned size")
    return spent / quantity


# --------------------------------------------------------------------------
# 汇总
# --------------------------------------------------------------------------


@dataclass
class Metrics:
    change_24h_pct: float
    rvol50: float
    quote_volume_24h_usd: float
    btc_change_24h_pct: float | None
    rel_strength_pp: float | None
    last_closed_hour_ms: int


def build_metrics(
    candles: Sequence[Candle],
    btc_candles: Sequence[Candle] | None,
    rvol_basis: str = settings.RVOL_BASIS,
    now_ms: int | None = None,
) -> Metrics:
    """在数据入口统一裁剪一次，之后全部用纯序列计算。"""
    closed = closed_candles(candles, now_ms=now_ms)
    if not closed:
        raise InsufficientHistory("no closed candles")

    volumes = volumes_of(closed)
    change = rolling_change_pct(closes_of(closed))
    rvol = rvol50(volumes, basis=rvol_basis)
    volume = quote_volume_24h(volumes)

    btc_change: float | None = None
    rel: float | None = None
    if btc_candles:
        btc_closed = closed_candles(btc_candles, now_ms=now_ms)
        try:
            btc_change = rolling_change_pct(closes_of(btc_closed))
            rel = relative_strength_pp(change, btc_change)
        except InsufficientHistory:
            btc_change = None

    return Metrics(
        change_24h_pct=change,
        rvol50=rvol,
        quote_volume_24h_usd=volume,
        btc_change_24h_pct=btc_change,
        rel_strength_pp=rel,
        last_closed_hour_ms=closed[-1].open_time_ms,
    )
