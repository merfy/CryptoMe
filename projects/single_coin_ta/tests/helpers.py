"""测试用的日线构造器。确定性、无网络。"""

from __future__ import annotations

from projects.single_coin_ta.clients.binance import Candle
from projects.single_coin_ta.config import settings

DAY_MS = settings.DAY_MS
# 任意固定起点，只为让 open_time_ms 是 86400000 的整数倍。
BASE_MS = 1_500_000_000_000


def candle(
    index: int,
    open_: float,
    high: float,
    low: float,
    close: float,
    *,
    volume: float = 1.0,
    quote_volume: float | None = None,
    base_ms: int = BASE_MS,
) -> Candle:
    return Candle(
        open_time_ms=base_ms + index * DAY_MS,
        open=open_,
        high=high,
        low=low,
        close=close,
        volume=volume,
        quote_volume=quote_volume if quote_volume is not None else close * 1_000_000.0,
    )


def from_closes(
    closes: list[float],
    *,
    spread: float = 1.0,
    opens: list[float] | None = None,
    base_ms: int = BASE_MS,
) -> list[Candle]:
    # high/low 取 close ± spread/2；开盘价默认等于前一根收盘，首根等于自身收盘。
    # 这样「成交在第 t+1 根开盘」的口径可以直接断言（文档第 4.2 节）。
    daily: list[Candle] = []
    for index, close in enumerate(closes):
        open_ = opens[index] if opens is not None else (closes[index - 1] if index else close)
        daily.append(
            candle(
                index,
                open_,
                max(open_, close) + spread / 2.0,
                min(open_, close) - spread / 2.0,
                close,
                base_ms=base_ms,
            )
        )
    return daily


def ramp(
    count: int,
    *,
    start: float = 100.0,
    step: float = 1.0,
    spread: float = 0.5,
    base_ms: int = BASE_MS,
) -> list[Candle]:
    # close[i] = start + i × step；step 为正就是单调上升。
    return from_closes(
        [start + index * step for index in range(count)],
        spread=spread,
        base_ms=base_ms,
    )
