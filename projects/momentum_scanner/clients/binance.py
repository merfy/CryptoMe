"""Binance 现货公开行情客户端（委托给 crypto_core.market_data）。"""

from __future__ import annotations

from crypto_core.http import Fetcher
from crypto_core.market_data import (
    BinanceSpotClient,
    Ticker,
    top_of_book,
)
from crypto_core.models import Candle, parse_candles
from projects.momentum_scanner.config import settings


class BinanceClient(BinanceSpotClient):
    def __init__(
        self,
        base_url: str = settings.BINANCE_BASE_URL,
        proxy: str | None = None,
        fetch: Fetcher | None = None,
    ) -> None:
        super().__init__(
            base_url=base_url,
            proxy=proxy,
            fetch=fetch,
            timeout=settings.HTTP_TIMEOUT_SECONDS,
            quote_asset=settings.QUOTE_ASSET,
        )


__all__ = [
    "BinanceClient",
    "Candle",
    "Ticker",
    "parse_candles",
    "top_of_book",
]
