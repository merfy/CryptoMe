"""入场层 + 一票否决（docs/03 第 4.2 / 4.5 节）。

判定顺序：先算状态层，再算通道，最后把否决项并起来。触发条件是
```close[t] > max(high[t-n .. t-1])```，通道**不含当前 bar**，成交按 `t+1` 开盘 ——
所以这里给出的 `entry_price` 是**参考入场价（= close[t]）**，真正的成交价由回放
按下一根的开盘价决定，`stop0` 也按实际成交价重算（第 4.3 节）。

不碰网络、不读文件：数据由调用方喂进来。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from projects.single_coin_ta.clients.binance import Candle
from projects.single_coin_ta.config import settings
from projects.single_coin_ta.services import indicator_service, regime_service
from projects.single_coin_ta.services.regime_service import Regime


@dataclass(frozen=True)
class Signal:
    symbol: str
    as_of_ms: int
    triggered: bool
    regime: Regime
    donchian_upper: float | None
    entry_price: float | None      # 参考入场价 = close[t]；实际成交按 t+1 开盘
    stop_price: float | None
    stop_distance_pct: float | None
    atr: float | None
    veto_codes: tuple[str, ...]
    notes: tuple[str, ...]


def evaluate(
    symbol: str,
    daily: Sequence[Candle],
    *,
    now_ms: int | None = None,
    quote_volume_24h: float | None = None,
    btc_daily: Sequence[Candle] | None = None,
    params: dict | None = None,
    name: str = "",
    coin_id: str = "",
) -> Signal:
    """单币判定入口。``daily`` 必须是已收盘、已排序的日线。

    ``quote_volume_24h`` 与 ``name`` / ``coin_id`` 是可选的外部输入：没有就跳过
    对应的那一条否决（而不是当成通过），判定依据会写在 ``notes`` 里。
    """
    cfg = settings.resolve_params(params)
    min_bars = int(cfg["REGIME_MIN_HISTORY_BARS"])
    entry_bars = int(cfg["ENTRY_DONCHIAN_BARS"])
    atr_bars = int(cfg["EXIT_ATR_BARS"])
    stop_mult = float(cfg["EXIT_STOP_ATR_MULT"])

    regime = regime_service.classify_regime(
        daily, btc_daily=btc_daily, params=cfg
    )
    notes: list[str] = []
    veto: list[str] = []

    if settings.is_excluded_symbol(symbol) or settings.is_tokenized_asset(name, coin_id):
        veto.append(settings.VETO_NOT_ELIGIBLE)
        notes.append(f"{symbol} 不是可分析的加密资产（稳定币锚定对 / 杠杆代币 / 代币化股票）")
    if len(daily) < min_bars:
        veto.append(settings.VETO_INSUFFICIENT_HISTORY)
        notes.append(f"已收盘日线 {len(daily)} 根 < {min_bars} 根")
    if not regime.tradable:
        veto.append(settings.VETO_REGIME_NOT_UP)
        notes.append(f"状态为「{regime.state}」，只做上升段")
    gap_ratio = regime_service.data_gap_ratio(daily)
    if gap_ratio > settings.MAX_DATA_GAP_RATIO:
        veto.append(settings.VETO_DATA_GAP)
        notes.append(f"日线缺口 {gap_ratio:.2%} > {settings.MAX_DATA_GAP_RATIO:.2%}")
    if quote_volume_24h is not None and quote_volume_24h < settings.MIN_QUOTE_VOLUME_24H_USD:
        veto.append(settings.VETO_ILLIQUID)
        notes.append(
            f"24h 现货成交额 {quote_volume_24h:,.0f} < {settings.MIN_QUOTE_VOLUME_24H_USD:,.0f} USDT"
        )

    upper = indicator_service.donchian_upper(daily, entry_bars)
    atr_value = indicator_service.atr(daily, atr_bars)
    close = daily[-1].close if daily else None
    entry_price = close
    stop_price = (
        None
        if close is None or atr_value is None
        else close - stop_mult * atr_value
    )
    stop_distance_pct = (
        None
        if not entry_price or stop_price is None or entry_price <= 0
        else (entry_price - stop_price) / entry_price * 100.0
    )

    if upper is None:
        notes.append(f"还没有 {entry_bars + 1} 根日线，算不出通道上沿")
    else:
        notes.append(
            f"通道上沿 {upper:,.8g} = max(high[t-{entry_bars} .. t-1])，不含当前 bar"
        )
    if atr_value is None:
        notes.append(f"还没有 {atr_bars + 1} 根日线，算不出 ATR{atr_bars}")
    else:
        notes.append(
            f"ATR{atr_bars}(Wilder) {atr_value:,.8g} → 初始止损 = 成交价 − {stop_mult:g}×ATR"
        )

    triggered = bool(
        not veto and upper is not None and close is not None and close > upper
    )
    if triggered:
        notes.append(
            f"close {close:,.8g} > 通道上沿 {upper:,.8g} → 触发；按第 t+1 根开盘价成交"
        )
        notes.append("无固定止盈：出场只有追踪止损一条路径（第 4.3 节）")
    elif not veto and upper is not None and close is not None:
        notes.append(
            f"close {close:,.8g} 未超过通道上沿 {upper:,.8g}，还差 "
            f"{(upper / close - 1) * 100:+.2f}%"
        )

    return Signal(
        symbol=symbol,
        as_of_ms=daily[-1].open_time_ms if daily else 0,
        triggered=triggered,
        regime=regime,
        donchian_upper=upper,
        entry_price=entry_price,
        stop_price=stop_price,
        stop_distance_pct=stop_distance_pct,
        atr=atr_value,
        veto_codes=tuple(veto),
        notes=tuple(notes),
    )
