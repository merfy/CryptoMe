"""币安现货历史 K 线客户端（委托给 crypto_core.market_data）。"""

from __future__ import annotations

import time  # noqa: F401
import urllib.request  # noqa: F401
from pathlib import Path
from typing import Optional

from crypto_core.market_data import (
    CACHE_COLUMNS,
    BinanceVisionClient,
    VisionFetcher as Fetcher,
    load_cache,
    month_strings,
    write_cache,
)
from crypto_core.models import (
    MICROSECOND_CUTOFF,
    Candle,
    closed_candles as _core_closed_candles,
    parse_candles,
)
from projects.single_coin_ta.config import settings


def closed_candles(
    candles: list[Candle] | tuple[Candle, ...] | object,
    interval_ms: int = settings.DAY_MS,
    now_ms: int | None = None,
) -> list[Candle]:
    return _core_closed_candles(candles, interval_ms=interval_ms, now_ms=now_ms)  # type: ignore[arg-type]


class VisionKlineClient(BinanceVisionClient):
    """data.binance.vision 现货归档客户端 + 本地 CSV 缓存（默认目录为 shared data/market/klines）。"""

    def __init__(
        self,
        base_url: str = settings.VISION_BASE_URL,
        market: str = settings.VISION_MARKET,
        data_dir: Path | None = None,
        proxy: str | None = None,
        timeout: float = settings.HTTP_TIMEOUT_SECONDS,
        max_retries: int = settings.HTTP_MAX_RETRIES,
        workers: int = settings.DOWNLOAD_WORKERS,
        fetch: Optional[Fetcher] = None,
    ) -> None:
        super().__init__(
            base_url=base_url,
            market=market,
            data_dir=Path(data_dir) if data_dir else settings.MARKET_DATA_DIR,
            proxy=proxy,
            timeout=timeout,
            max_retries=max_retries,
            backoff_seconds=settings.HTTP_BACKOFF_SECONDS,
            workers=workers,
            fetch=fetch,
        )


__all__ = [
    "CACHE_COLUMNS",
    "Candle",
    "Fetcher",
    "MICROSECOND_CUTOFF",
    "VisionKlineClient",
    "closed_candles",
    "load_cache",
    "month_strings",
    "parse_candles",
    "write_cache",
]
