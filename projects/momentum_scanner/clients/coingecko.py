"""CoinGecko 客户端：流通市值 + Binance 符号到 CoinGecko ID 的映射。

映射是本项目最大的数据质量风险点：符号只是短代码，不同项目会撞名
（视频里作者把 0G 念成 OG，两者涨跌完全相反）。所以这里不猜、不兜底，
解析不出来就明确返回 missing / ambiguous，由上层标记「映射未知」。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

from projects.momentum_scanner.config import settings
from projects.momentum_scanner.clients.http import Fetcher, get_json

STATUS_UNIQUE = "unique"
STATUS_AMBIGUOUS = "ambiguous"
STATUS_MISSING = "missing"


@dataclass(frozen=True)
class Resolution:
    base_asset: str
    status: str
    coingecko_id: str | None = None
    candidates: tuple[str, ...] = ()


@dataclass(frozen=True)
class MarketData:
    coingecko_id: str
    name: str
    symbol: str
    market_cap_usd: float | None
    total_volume_usd: float | None
    price_usd: float | None


class CoinGeckoClient:
    def __init__(
        self,
        base_url: str = settings.COINGECKO_BASE_URL,
        api_key: str | None = None,
        proxy: str | None = None,
        fetch: Fetcher | None = None,
        min_interval: float = settings.COINGECKO_MIN_INTERVAL_SECONDS,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.proxy = proxy
        self._injected = fetch
        self._min_interval = min_interval
        self._last_call = 0.0

    def _auth_headers(self) -> dict[str, str]:
        """Demo Key 用 `x-cg-demo-api-key` 请求头（Pro Key 才用 `x-cg-pro-api-key`）。

        2026-10-09 实测：key 放进 query（`?x_cg_demo_api_key=`）会被判成
        `10002 API Key Missing` 直接 401，三种 endpoint 都一样，只有请求头能用。
        """
        return {"x-cg-demo-api-key": self.api_key} if self.api_key else {}

    def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        if self._injected is not None:
            return self._injected(self.base_url + path, params or {}, settings.HTTP_TIMEOUT_SECONDS, self.proxy)

        elapsed = time.monotonic() - self._last_call
        if self._min_interval > 0 and elapsed < self._min_interval:
            time.sleep(self._min_interval - elapsed)

        try:
            return get_json(
                self.base_url + path,
                params,
                proxy=self.proxy,
                headers=self._auth_headers(),
            )
        finally:
            self._last_call = time.monotonic()

    def coins_list(self) -> list[dict[str, Any]]:
        return self._get("/coins/list")

    def markets(self, ids: Sequence[str]) -> dict[str, MarketData]:
        """批量取市值/成交额。单次最多 250 个 id，超出会自动分批。"""
        result: dict[str, MarketData] = {}
        unique_ids = [i for i in dict.fromkeys(ids) if i]
        for start in range(0, len(unique_ids), 250):
            chunk = unique_ids[start : start + 250]
            rows = self._get(
                "/coins/markets",
                {"vs_currency": "usd", "ids": ",".join(chunk), "per_page": 250, "page": 1},
            )
            for row in rows:
                result[row["id"]] = MarketData(
                    coingecko_id=row["id"],
                    name=row.get("name") or row["id"],
                    symbol=(row.get("symbol") or "").upper(),
                    market_cap_usd=_to_float(row.get("market_cap")),
                    total_volume_usd=_to_float(row.get("total_volume")),
                    price_usd=_to_float(row.get("current_price")),
                )
        return result

    def binance_spot_bases(
        self,
        coin_ids: Sequence[str],
        quote: str = settings.QUOTE_ASSET,
        chunk: int = settings.MAPPING_BATCH_SIZE,
    ) -> dict[str, str]:
        """问 CoinGecko：这些 coin id 分别以哪个 baseAsset 在 Binance 交易。

        返回 ``{coin_id: baseAsset}``，只包含 ``<baseAsset>/<quote>`` 现货对。

        这是解决符号撞名的**权威**依据：撞名的候选里只有真正在 Binance 上
        以该交易对挂牌的那个才会出现在结果里，例如 ``cardano`` 有、``binance-peg-cardano``
        没有。比"按市值挑大的"可靠，也不用人工维护白名单。
        """
        unique_ids = [i for i in dict.fromkeys(coin_ids) if i]
        result: dict[str, str] = {}
        for start in range(0, len(unique_ids), chunk):
            batch = unique_ids[start : start + chunk]
            payload = self._get(
                "/exchanges/binance/tickers",
                {
                    "include_exchange_logo": "false",
                    "page": 1,
                    "coin_ids": ",".join(batch),
                },
            )
            for row in payload.get("tickers", []):
                coin_id = row.get("coin_id")
                base = row.get("base")
                if coin_id and base and row.get("target") == quote:
                    result.setdefault(coin_id, base)
        return result


def _to_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


@dataclass
class SymbolMapper:
    """Binance baseAsset -> CoinGecko id 的解析器。"""

    _by_symbol: dict[str, list[str]] = field(default_factory=dict)
    _name_by_id: dict[str, str] = field(default_factory=dict)
    _cache: dict[str, Resolution] = field(default_factory=dict)

    @classmethod
    def from_coins(cls, coins: Iterable[dict[str, Any]]) -> "SymbolMapper":
        mapper = cls()
        for coin in coins:
            coin_id = coin.get("id")
            symbol = (coin.get("symbol") or "").lower()
            if not coin_id or not symbol:
                continue
            mapper._by_symbol.setdefault(symbol, []).append(coin_id)
            mapper._name_by_id[coin_id] = coin.get("name") or coin_id
        return mapper

    @property
    def known_ids(self) -> set[str]:
        return set(self._name_by_id)

    def candidates(self, base_asset: str) -> tuple[str, ...]:
        return tuple(self._by_symbol.get(base_asset.lower(), ()))

    def name_of(self, coin_id: str) -> str:
        return self._name_by_id.get(coin_id, "")

    def is_tokenized_asset(self, coin_id: str) -> bool:
        """这个 coin id 是不是代币化股票 / 杠杆 ETF。

        必须作用在**已经自证身份的 coin id** 上，不能按 baseAsset 判断：同一个符号
        在 CoinGecko 可能既有真币、也有代币化股票（`CFX` → `conflux-token` /
        `cf-industries-xstock`），按符号匹配会误杀。
        """
        return settings.is_tokenized_asset(self._name_by_id.get(coin_id, ""), coin_id)

    def resolve(self, base_asset: str) -> Resolution:
        key = base_asset.lower()
        cached = self._cache.get(key)
        if cached is not None:
            return cached

        matches = self._by_symbol.get(key, [])
        if not matches:
            resolution = Resolution(base_asset=base_asset, status=STATUS_MISSING)
        elif len(matches) == 1:
            resolution = Resolution(
                base_asset=base_asset, status=STATUS_UNIQUE, coingecko_id=matches[0]
            )
        else:
            # 撞名时不猜。宁可标记为未知，也不要给出一个错误的市值。
            resolution = Resolution(
                base_asset=base_asset,
                status=STATUS_AMBIGUOUS,
                candidates=tuple(sorted(matches)),
            )
        self._cache[key] = resolution
        return resolution

    def resolve_many(self, base_assets: Iterable[str]) -> dict[str, Resolution]:
        # 大小写不同视为同一个资产，只解析一次。
        seen: dict[str, Resolution] = {}
        for asset in base_assets:
            key = asset.lower()
            if key not in seen:
                seen[key] = self.resolve(asset)
        return {resolution.base_asset: resolution for resolution in seen.values()}
