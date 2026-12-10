"""测试用构造器与假客户端：全部离线，不碰网络。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

from projects.momentum_scanner.clients.binance import Candle, Ticker

HOUR_MS = 3_600_000
# 固定的「当前时间」，让所有测试都不依赖真实时钟。
NOW_MS = 1_800_000_000_000


def candle(
    open_time_ms: int,
    open_: float,
    high: float,
    low: float,
    close: float,
    quote_volume: float,
) -> Candle:
    return Candle(
        open_time_ms=open_time_ms,
        open=open_,
        high=high,
        low=low,
        close=close,
        volume=quote_volume / max(close, 1e-9),
        quote_volume=quote_volume,
    )


def flat_candles(
    count: int,
    price: float = 1.0,
    volume: float = 100_000.0,
    end_open_ms: int = NOW_MS - HOUR_MS,
) -> list[Candle]:
    """count 根横盘 K 线，最后一根的开盘时间是 end_open_ms。"""
    start = end_open_ms - (count - 1) * HOUR_MS
    return [
        candle(start + i * HOUR_MS, price, price * 1.001, price * 0.999, price, volume)
        for i in range(count)
    ]


def ramp_candles(
    count: int,
    volumes: Sequence[float],
    first_price: float,
    last_price: float,
    end_open_ms: int = NOW_MS - HOUR_MS,
) -> list[Candle]:
    """价格从 first_price 线性走到 last_price，成交量逐根取自 volumes。"""
    start = end_open_ms - (count - 1) * HOUR_MS
    span = count - 1 if count > 1 else 1
    result: list[Candle] = []
    for i in range(count):
        price = first_price + (last_price - first_price) * (i / span)
        prev = first_price + (last_price - first_price) * (max(i - 1, 0) / span)
        result.append(
            candle(
                start + i * HOUR_MS,
                prev,
                max(prev, price) * 1.002,
                min(prev, price) * 0.998,
                price,
                volumes[i],
            )
        )
    return result


def make_series(
    total: int = 1300,
    baseline_price: float = 1.0,
    baseline_volume: float = 100_000.0,
    recent_hours: int = 24,
    recent_volume: float = 500_000.0,
    recent_gain_pct: float = 12.0,
    end_open_ms: int = NOW_MS - HOUR_MS,
) -> list[Candle]:
    """构造「长期横盘 + 最近 24 小时放量上涨」的教科书行情。

    默认参数下：24h 涨幅 12%，RVOL50(day) = 5.0，24h 成交额 12,000,000。
    """
    quiet = flat_candles(
        total - recent_hours,
        price=baseline_price,
        volume=baseline_volume,
        end_open_ms=end_open_ms - recent_hours * HOUR_MS,
    )
    hot = ramp_candles(
        recent_hours,
        volumes=[recent_volume] * recent_hours,
        first_price=baseline_price,
        last_price=baseline_price * (1 + recent_gain_pct / 100.0),
        end_open_ms=end_open_ms,
    )
    return quiet + hot


@dataclass
class FakeBinance:
    """只实现 ScanService 用到的接口。"""

    candles_by_symbol: dict[str, list[Candle]] = field(default_factory=dict)
    ticker_rows: dict[str, Ticker] = field(default_factory=dict)
    symbol_list: list[str] = field(default_factory=list)
    depth_rows: dict[str, dict[str, Any]] = field(default_factory=dict)
    kline_calls: list[str] = field(default_factory=list)

    def spot_usdt_symbols(self, exchange_info: dict[str, Any] | None = None) -> list[str]:
        return list(self.symbol_list)

    def tickers(self) -> dict[str, Ticker]:
        return dict(self.ticker_rows)

    def klines(self, symbol: str, interval: str = "1h", limit: int = 1000, end_time_ms=None):
        self.kline_calls.append(symbol)
        rows = self.candles_by_symbol.get(symbol, [])
        if end_time_ms is not None:
            rows = [c for c in rows if c.open_time_ms <= end_time_ms]
        return [_to_row(c) for c in rows[-limit:]]

    def klines_history(
        self, symbol: str, interval: str, end_time_ms: int, total: int, page_limit: int = 1000
    ):
        return self.klines(symbol, interval, limit=total, end_time_ms=end_time_ms)

    def depth(self, symbol: str, limit: int = 100) -> dict[str, Any]:
        return self.depth_rows.get(symbol, {"bids": [], "asks": []})


@dataclass
class FakeFutures:
    """假合约客户端：只实现 ScanService 用到的两个方法。"""

    perps: list[str] = field(default_factory=list)
    snapshots: dict[str, Any] = field(default_factory=dict)
    calls: list[str] = field(default_factory=list)

    def perp_symbols(self) -> set[str]:
        return set(self.perps)

    def leverage_snapshot(self, symbol: str, end_time_ms: int | None = None):
        self.calls.append(symbol)
        return self.snapshots.get(symbol)


def leverage_snapshot(oi_change_pct: float = 80.0, funding_8h_pct: float = 0.20,
                      oi_notional_usd: float = 50_000_000.0):
    """构造一份杠杆快照。默认参数是「OI 与资金费率双双极端」的触发态。"""
    from projects.momentum_scanner.clients.binance_futures import LeverageSnapshot
    return LeverageSnapshot(
        oi_change_24h_pct=oi_change_pct,
        funding_8h_pct=funding_8h_pct,
        oi_notional_usd=oi_notional_usd,
        window_hours=24.0,
        funding_interval_hours=8.0,
    )


def _to_row(c: Candle) -> list[Any]:
    return [
        c.open_time_ms,
        str(c.open),
        str(c.high),
        str(c.low),
        str(c.close),
        str(c.volume),
        c.open_time_ms + HOUR_MS - 1,
        str(c.quote_volume),
    ]


def book(best_bid: float, best_ask: float, size: float = 100_000.0) -> dict[str, Any]:
    return {"bids": [[str(best_bid), str(size)]], "asks": [[str(best_ask), str(size)]]}


def coins_list(entries: Iterable[tuple[str, str, str]]) -> list[dict[str, str]]:
    return [{"id": i, "symbol": s, "name": n} for i, s, n in entries]


def make_candidate(
    symbol: str = "HOTUSDT",
    *,
    name: str = "Hot Token",
    tier: str | None = None,
    score: int = 5,
    data_quality: str = "正常",
    conditions=None,
    veto=None,
    change_24h_pct: float | None = 12.0,
    rvol50: float | None = 5.0,
    market_cap_usd: float | None = 50_000_000.0,
    quote_volume_24h_usd: float | None = 24_000_000.0,
    btc_change_24h_pct: float | None = -1.0,
    rel_strength_pp: float | None = 13.0,
    price: float = 1.234,
    coingecko_id: str | None = "hot",
):
    """构造一个 Candidate；默认是一个完整的 5/5 强势候选。"""
    from projects.momentum_scanner.services.scan_service import Candidate
    from projects.momentum_scanner.services.scoring_service import ConditionResult
    from projects.momentum_scanner.services.veto_service import VetoHit

    if tier is None:
        tier = "强势候选" if score >= 5 else ("观察候选" if score == 4 else None)
    if conditions is None:
        conditions = [
            ConditionResult("change_24h_pct", "24h涨幅", change_24h_pct, ">=10%", True),
            ConditionResult("rvol50", "RVOL50", rvol50, ">=3x", True),
            ConditionResult("market_cap_usd", "流通市值", market_cap_usd,
                            "10,000,000~10,000,000,000 USD", True),
            ConditionResult("quote_volume_24h_usd", "24h成交额", quote_volume_24h_usd,
                            ">=10,000,000 USD", True),
            ConditionResult("rel_strength_pp", "相对BTC强度", rel_strength_pp, ">=5 个百分点", True),
        ]
    return Candidate(
        symbol=symbol,
        asset=symbol.replace("USDT", ""),
        name=name,
        coingecko_id=coingecko_id,
        price=price,
        change_24h_pct=change_24h_pct,
        rvol50=rvol50,
        market_cap_usd=market_cap_usd,
        quote_volume_24h_usd=quote_volume_24h_usd,
        btc_change_24h_pct=btc_change_24h_pct,
        rel_strength_pp=rel_strength_pp,
        conditions=conditions,
        score=score,
        tier=tier,
        data_quality=data_quality,
        veto=list(veto or []),
    )


def make_result(candidates=None, **overrides):
    from projects.momentum_scanner.services.scan_service import ScanResult

    candidates = list(candidates or [])
    params = dict(
        scanned_symbols=491,
        prescreened_skipped=481,
        full_computed=len(candidates),
        end_utc="2026-09-30T09:00:00+00:00",
        scan_started_utc="2026-09-30T08:44:09+00:00",
        rvol_basis="day",
        duration_seconds=12.5,
        candidates=candidates,
        btc_change_24h_pct=-0.97,
    )
    params.update(overrides)
    return ScanResult(**params)
