"""状态层：Weinstein 四阶段压成两个可判定的维度（docs/03 第 4.1 节）。

    上升  close > ma_long 且 slope_pct > 0   → 允许做多（Stage 2）
    筑底  close > ma_long 且 slope_pct ≤ 0   → 不做（Stage 1）
    派发  close < ma_long 且 slope_pct > 0   → 不做（Stage 3）
    下跌  close < ma_long 且 slope_pct ≤ 0   → 不做（Stage 4）
    未知  已收盘 K 线不足 230 根             → 不做

历史不足时给「未知」而不是硬塞进「下跌」：第 6.6 节的第 6 条自查说的就是这件事，
把「还没算出来」说成「在跌」会污染语料。

`rs_vs_btc_pp`（90 日跑赢 BTC 多少个百分点）**只记录、不拦截**。理由是它会给样本
再砍一刀，而 CryptoMomentum 的教训是「不要凭直觉加规则」——它进 6.3 节的排除项，
不进默认规则。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence

from projects.single_coin_ta.clients.binance import Candle
from projects.single_coin_ta.config import settings
from projects.single_coin_ta.services import indicator_service


@dataclass(frozen=True)
class Regime:
    state: str
    tradable: bool
    as_of_ms: int
    close: float
    ma_long: float | None
    slope_pct: float | None
    rs_vs_btc_pp: float | None
    reasons: tuple[str, ...]  # 判定依据，逐条可打印


def state_at(
    close: float,
    ma_long: float | None,
    slope: float | None,
    *,
    history_bars: int,
    min_history_bars: int,
) -> tuple[str, bool]:
    """单点判定：返回 (状态, 允许做多)。回放与实时判定共用这一份。"""
    if history_bars < min_history_bars or ma_long is None or slope is None:
        return settings.STATE_UNKNOWN, False
    if close > ma_long and slope > 0:
        return settings.STATE_UP, True
    if close > ma_long:
        return settings.STATE_BASE, False
    if slope > 0:
        return settings.STATE_DISTRIBUTION, False
    return settings.STATE_DOWN, False


def return_pct(closes: Sequence[float], lookback: int) -> float | None:
    """过去 ``lookback`` 根的涨幅（百分点）。历史不够或起点非正给 None。"""
    if len(closes) < lookback + 1:
        return None
    reference = closes[-(lookback + 1)]
    if reference <= 0:
        return None
    return (closes[-1] / reference - 1.0) * 100.0


def relative_strength_pp(
    closes: Sequence[float],
    btc_closes: Sequence[float] | None,
    lookback: int,
) -> float | None:
    """该币 ``lookback`` 日涨幅 − BTC 同期涨幅，单位百分点。"""
    if not btc_closes:
        return None
    own = return_pct(closes, lookback)
    if own is None:
        return None
    benchmark = return_pct(btc_closes, lookback)
    return None if benchmark is None else own - benchmark


def _aligned_btc_closes(
    daily: Sequence[Candle], btc_daily: Sequence[Candle] | None
) -> list[float] | None:
    """把 BTC 序列裁到与该币最后一根同一时间点，保证两边算的是同一段。"""
    if not daily or not btc_daily:
        return None
    as_of = daily[-1].open_time_ms
    closes = [c.close for c in btc_daily if c.open_time_ms <= as_of]
    return closes or None


def classify_regime(
    daily: Sequence[Candle],
    *,
    btc_daily: Sequence[Candle] | None = None,
    params: dict | None = None,
) -> Regime:
    """``daily`` 必须是已收盘、已排序的日线；历史不足返回 ``state="未知"``。"""
    cfg = settings.resolve_params(params)
    ma_bars = int(cfg["REGIME_MA_LONG_BARS"])
    slope_bars = int(cfg["REGIME_SLOPE_BARS"])
    min_bars = int(cfg["REGIME_MIN_HISTORY_BARS"])
    rs_bars = int(cfg["REGIME_RS_LOOKBACK_BARS"])

    if not daily:
        return Regime(
            state=settings.STATE_UNKNOWN,
            tradable=False,
            as_of_ms=0,
            close=0.0,
            ma_long=None,
            slope_pct=None,
            rs_vs_btc_pp=None,
            reasons=("没有已收盘日线",),
        )

    closes = [c.close for c in daily]
    ma_series = indicator_service.sma_series(closes, ma_bars)
    slope_series = indicator_service.slope_pct_series(ma_series, slope_bars)
    ma_long = ma_series[-1]
    slope = slope_series[-1]
    close = closes[-1]
    bars = len(daily)
    state, tradable = state_at(
        close, ma_long, slope, history_bars=bars, min_history_bars=min_bars
    )

    reasons: list[str] = [f"已收盘日线 {bars} 根（门槛 {min_bars}）"]
    if ma_long is None:
        reasons.append(f"MA{ma_bars} 还差 {ma_bars - bars} 根，算不出")
    else:
        gap_pct = (close / ma_long - 1.0) * 100.0
        reasons.append(f"close {close:,.8g} / MA{ma_bars} {ma_long:,.8g}（{gap_pct:+.2f}%）")
    if slope is None:
        reasons.append(f"MA{ma_bars} 的 {slope_bars} 日斜率还差 {slope_bars} 根，算不出")
    else:
        reasons.append(f"MA{ma_bars} 的 {slope_bars} 日斜率为 {slope:+.2f}%")

    btc_closes = _aligned_btc_closes(daily, btc_daily)
    rs_pp = relative_strength_pp(closes, btc_closes, rs_bars)
    if rs_pp is None:
        reasons.append(f"相对 BTC 强度：数据不足（要 {rs_bars + 1} 根两边都齐）")
    else:
        reasons.append(f"相对 BTC {rs_bars} 日强度 {rs_pp:+.2f}pp（只记录，不拦截）")
    reasons.append(
        f"状态 {state} → {'允许做多' if tradable else '不允许做多'}"
    )

    return Regime(
        state=state,
        tradable=tradable,
        as_of_ms=daily[-1].open_time_ms,
        close=close,
        ma_long=ma_long,
        slope_pct=slope,
        rs_vs_btc_pp=rs_pp,
        reasons=tuple(reasons),
    )


def data_gap_ratio(daily: Sequence[Candle], interval_ms: int = settings.DAY_MS) -> float:
    """首尾之间缺了多少比例的日线。单调、纯函数，供一票否决 `DATA_GAP` 用。"""
    if len(daily) < 2:
        return 0.0
    span = daily[-1].open_time_ms - daily[0].open_time_ms
    expected = span // interval_ms + 1
    if expected <= 0:
        return 0.0
    return max(0.0, 1.0 - len(daily) / expected)
