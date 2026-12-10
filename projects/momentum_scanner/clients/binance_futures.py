"""Binance USDT 永续（USDⓈ-M）公开行情客户端。

只为一件事服务：判断「杠杆是不是挤到极点了」——`VETO_LEVERAGE`。用到的两个数据
都是公开接口，不需要 API Key。

两个实测出来的口径问题，不处理就会算错：

1. **资金费率要先按结算周期归一化。** Binance 的 `fundingIntervalHours` 有 8h / 4h / 1h
   三种（实测 `/fapi/v1/fundingInfo` 的 805 条里三种都有）。直接比较「每次结算的费率」
   会把 4h 结算的币算得过于温和，所以统一折算成 8 小时等价值 `rate * 8 / interval`。
   规则原文是「8h Funding > +0.10%」，折算后才对得上。
2. **OI 历史只保留最近 30 天。** 更早的时点 `/futures/data/openInterestHist` 会返回
   HTTP 400（`parameter 'endTime' is invalid`），所以超过 30 天的历史回归里这条否决
   只能是 unknown。这是数据源边界，不是能修的 bug。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from projects.momentum_scanner.config import settings
from projects.momentum_scanner.clients.http import Fetcher, get_json

HOUR_MS = 3_600_000

# 规则的窗口是 24 小时。若 OI 序列实际跨度明显短于这个值，宁可返回 unknown，
# 也不要拿 3 小时的涨幅去套「24h +50%」的阈值。
OI_WINDOW_HOURS = 24
MIN_OI_WINDOW_HOURS = 20


@dataclass(frozen=True)
class LeverageSnapshot:
    oi_change_24h_pct: float
    funding_8h_pct: float
    oi_notional_usd: float
    window_hours: float
    funding_interval_hours: float


class BinanceFuturesClient:
    def __init__(
        self,
        base_url: str = settings.BINANCE_FUTURES_BASE_URL,
        proxy: str | None = None,
        fetch: Fetcher | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.proxy = proxy
        self._injected = fetch
        # 每个进程只问一次：哪些币有合约、各自的资金费率结算周期。
        self._perp_symbols: set[str] | None = None
        self._funding_intervals: Mapping[str, float] | None = None

    def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        if self._injected is not None:
            return self._injected(
                self.base_url + path, params or {}, settings.HTTP_TIMEOUT_SECONDS, self.proxy
            )
        return get_json(self.base_url + path, params, proxy=self.proxy)

    # -- 元数据 ---------------------------------------------------------

    def exchange_info(self) -> dict[str, Any]:
        return self._get("/fapi/v1/exchangeInfo")

    def perp_symbols(self) -> set[str]:
        """可交易的 USDT 永续。用它先挡掉没有合约的现货币，省掉必然失败的请求。"""
        if self._perp_symbols is None:
            info = self.exchange_info()
            self._perp_symbols = {
                entry["symbol"]
                for entry in info.get("symbols", [])
                if entry.get("status") == "TRADING"
                and entry.get("contractType") == "PERPETUAL"
                and entry.get("quoteAsset") == settings.QUOTE_ASSET
            }
        return self._perp_symbols

    def funding_intervals(self) -> Mapping[str, float]:
        """symbol -> 资金费率结算周期（小时）。缺失时按 Binance 默认的 8h 处理。"""
        if self._funding_intervals is None:
            rows = self._get("/fapi/v1/fundingInfo")
            self._funding_intervals = {
                row["symbol"]: float(row.get("fundingIntervalHours") or 8.0)
                for row in rows
                if row.get("symbol")
            }
        return self._funding_intervals

    # -- 杠杆数据 -------------------------------------------------------

    def leverage_snapshot(
        self, symbol: str, end_time_ms: int | None = None
    ) -> LeverageSnapshot | None:
        """24h OI 变化 + 8h 等值资金费率。数据不足返回 None（调用方记 unknown）。"""
        history = self._get(
            "/futures/data/openInterestHist",
            {
                "symbol": symbol,
                "period": "1h",
                "limit": OI_WINDOW_HOURS + 1,
                "endTime": end_time_ms,
            },
        )
        points = [
            row
            for row in history or []
            if row.get("sumOpenInterestValue") not in (None, "")
        ]
        if len(points) < 2:
            return None

        latest = points[-1]
        latest_ms = int(latest["timestamp"])
        target_ms = latest_ms - OI_WINDOW_HOURS * HOUR_MS
        # 取最接近「24 小时前」的那个点：序列末尾可能缺几个点，不能直接 points[0]。
        base = min(points, key=lambda row: abs(int(row["timestamp"]) - target_ms))
        window_hours = (latest_ms - int(base["timestamp"])) / HOUR_MS
        if window_hours < MIN_OI_WINDOW_HOURS:
            return None

        oi_now = float(latest["sumOpenInterestValue"])
        oi_then = float(base["sumOpenInterestValue"])
        if oi_then <= 0:
            return None

        rate = self._funding_rate(symbol, end_time_ms)
        if rate is None:
            return None
        interval = self.funding_intervals().get(symbol, 8.0) or 8.0

        return LeverageSnapshot(
            oi_change_24h_pct=(oi_now / oi_then - 1.0) * 100.0,
            funding_8h_pct=rate * (8.0 / interval) * 100.0,
            oi_notional_usd=oi_now,
            window_hours=window_hours,
            funding_interval_hours=interval,
        )

    def _funding_rate(self, symbol: str, end_time_ms: int | None) -> float | None:
        """实时取「当前费率」，历史取「该时点之前最后一次已结算的费率」。

        这两者的口径略有差异（前者是即将结算的预测值，后者是已发生的值），
        但都是 Binance 在该时点对外公布的同一个字段，回测里不会引入后视镜。
        """
        if end_time_ms is None:
            data = self._get("/fapi/v1/premiumIndex", {"symbol": symbol})
            if not isinstance(data, Mapping) or data.get("lastFundingRate") is None:
                return None
            return float(data["lastFundingRate"])

        rows: Sequence[Mapping[str, Any]] = self._get(
            "/fapi/v1/fundingRate",
            {"symbol": symbol, "limit": 1, "endTime": end_time_ms},
        )
        if not rows or rows[-1].get("fundingRate") is None:
            return None
        return float(rows[-1]["fundingRate"])
