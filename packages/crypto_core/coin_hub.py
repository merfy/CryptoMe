"""Symbol catalog, on-demand daily kline ingestion queue, and unified /coin/:symbol quant hub."""

from __future__ import annotations

import json
import os
import re
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from crypto_core.http import get_json
from crypto_core.market_data import (
    LEVERAGED_TOKEN_SUFFIXES,
    STABLE_BASE_ASSETS,
    list_cached_symbols,
    load_cache,
    load_symbol_candles,
    write_cache,
)
from crypto_core.market_overview import (
    BINANCE_FAPI_URL,
    BINANCE_SPOT_URL,
    MarketOverviewService,
    classify_oi_quadrant,
)
from crypto_core.models import Candle, parse_candles
from crypto_core.paths import MARKET_DATA_DIR, SCANNER_DATA_DIR

JsonFetcher = Callable[[str, Mapping[str, Any], float, str | None], Any]

_SYMBOL_RE = re.compile(r"^[A-Z0-9]{2,15}USDT$")

_COIN_ALIASES: dict[str, tuple[str, ...]] = {
    "BTC": ("btc", "bitcoin", "比特币", "大饼"),
    "ETH": ("eth", "ethereum", "以太坊", "以太"),
    "SOL": ("sol", "solana", "索拉纳"),
    "BNB": ("bnb", "binance coin", "币安币"),
    "XRP": ("xrp", "ripple", "瑞波"),
    "DOGE": ("doge", "dogecoin", "狗狗币"),
    "ADA": ("ada", "cardano", "艾达"),
    "AVAX": ("avax", "avalanche", "雪崩"),
    "SUI": ("sui",),
    "LINK": ("link", "chainlink"),
    "TON": ("ton", "toncoin"),
    "DOT": ("dot", "polkadot"),
    "NEAR": ("near",),
    "APT": ("apt", "aptos"),
    "ARB": ("arb", "arbitrum"),
    "OP": ("op", "optimism"),
    "PEPE": ("pepe",),
    "SHIB": ("shib", "shiba"),
    "UNI": ("uni", "uniswap"),
    "AAVE": ("aave",),
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _default_proxy(explicit: str | None) -> str | None:
    if explicit is not None:
        return explicit
    return (
        os.environ.get("HTTPS_PROXY")
        or os.environ.get("https_proxy")
        or os.environ.get("HTTP_PROXY")
        or os.environ.get("http_proxy")
        or None
    )


def _to_float(val: Any) -> float | None:
    if val in (None, ""):
        return None
    try:
        out = float(val)
    except (TypeError, ValueError):
        return None
    return out if out == out else None


def _compute_sma(candles: Sequence[Candle], window: int) -> float | None:
    if len(candles) < window:
        return None
    tail = candles[-window:]
    return sum(c.close for c in tail) / float(window)


def _trend_state(
    price: float | None,
    sma50: float | None,
    sma200: float | None,
) -> tuple[str, str, str]:
    if price is None or price <= 0 or sma50 is None or sma200 is None:
        return ("unknown", "趋势未知", "neutral")
    if price >= sma50 and price >= sma200 and sma50 >= sma200:
        return ("bull", "多头排列", "pos")
    if price >= sma50 and price < sma200:
        return ("recovering", "反弹修复", "warn")
    if price < sma50 and price >= sma200:
        return ("pullback", "多头回踩", "warn")
    return ("bear", "空头压制", "neg")


class SymbolCatalog:
    """Compliant Binance USDT trading pair catalog with disk persistence and fast search."""

    def __init__(
        self,
        *,
        market_data_dir: Path | None = None,
        proxy: str | None = None,
        json_fetcher: JsonFetcher | None = None,
        timeout: float = 10.0,
    ) -> None:
        self.market_data_dir = Path(market_data_dir) if market_data_dir else MARKET_DATA_DIR
        self.proxy = _default_proxy(proxy)
        self._json_fetcher = json_fetcher
        self.timeout = timeout
        self._lock = threading.Lock()
        self._items: list[dict[str, Any]] = []
        self._by_symbol: dict[str, dict[str, Any]] = {}
        self._load_from_disk()

    @property
    def catalog_path(self) -> Path:
        return self.market_data_dir / "symbol_catalog.json"

    def _get_json(self, url: str, params: Mapping[str, Any] | None = None) -> Any:
        if self._json_fetcher is not None:
            return self._json_fetcher(url, params or {}, self.timeout, self.proxy)
        return get_json(url, params, timeout=self.timeout, proxy=self.proxy, max_retries=2, backoff_seconds=0.5)

    def _load_from_disk(self) -> None:
        if not self.catalog_path.is_file():
            return
        try:
            raw = json.loads(self.catalog_path.read_text(encoding="utf-8"))
            items = raw.get("items") if isinstance(raw, dict) else None
            if isinstance(items, list):
                with self._lock:
                    self._items = items
                    self._by_symbol = {str(it["symbol"]): it for it in items if it.get("symbol")}
        except Exception:
            pass

    def _save_to_disk(self, items: list[dict[str, Any]]) -> None:
        try:
            self.catalog_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.catalog_path.with_suffix(".tmp")
            tmp.write_text(
                json.dumps({"updated_at": _now_iso(), "items": items}, ensure_ascii=False),
                encoding="utf-8",
            )
            tmp.replace(self.catalog_path)
        except Exception:
            pass

    def sync(self, *, allow_network: bool = True) -> list[dict[str, Any]]:
        if not allow_network:
            return self._fallback_from_local()

        try:
            with ThreadPoolExecutor(max_workers=3) as pool:
                f_info = pool.submit(self._get_json, f"{BINANCE_SPOT_URL}/api/v3/exchangeInfo")
                f_tick = pool.submit(self._get_json, f"{BINANCE_SPOT_URL}/api/v3/ticker/24hr")
                f_prem = pool.submit(self._get_json, f"{BINANCE_FAPI_URL}/fapi/v1/premiumIndex")

                info = f_info.result()
                tickers = f_tick.result()
                try:
                    prems = f_prem.result()
                except Exception:
                    prems = []

            ticker_map = {str(r["symbol"]): r for r in (tickers or []) if isinstance(r, Mapping) and r.get("symbol")}
            perp_set = {str(r["symbol"]) for r in (prems or []) if isinstance(r, Mapping) and r.get("symbol")}

            items: list[dict[str, Any]] = []
            for entry in (info or {}).get("symbols", []):
                if entry.get("status") != "TRADING" or entry.get("quoteAsset") != "USDT":
                    continue
                if entry.get("isSpotTradingAllowed") is False:
                    continue
                base = str(entry.get("baseAsset") or "").upper()
                if not base or base in STABLE_BASE_ASSETS or base.endswith(LEVERAGED_TOKEN_SUFFIXES):
                    continue
                sym = str(entry.get("symbol") or "").upper()
                if not sym:
                    continue
                t = ticker_map.get(sym) or {}
                items.append(
                    {
                        "symbol": sym,
                        "base_asset": base,
                        "has_perp": sym in perp_set,
                        "price": _to_float(t.get("lastPrice")),
                        "change_24h_pct": _to_float(t.get("priceChangePercent")),
                        "quote_volume_24h_usd": _to_float(t.get("quoteVolume")) or 0.0,
                    }
                )

            items.sort(key=lambda it: float(it.get("quote_volume_24h_usd") or 0.0), reverse=True)
            if items:
                with self._lock:
                    self._items = items
                    self._by_symbol = {it["symbol"]: it for it in items}
                self._save_to_disk(items)
                return list(items)
        except Exception:
            pass

        return self._fallback_from_local()

    def _fallback_from_local(self) -> list[dict[str, Any]]:
        with self._lock:
            if self._items:
                return list(self._items)
        local_syms = list_cached_symbols("1d", self.market_data_dir)
        items = [
            {
                "symbol": sym,
                "base_asset": sym[:-4] if sym.endswith("USDT") else sym,
                "has_perp": False,
                "price": None,
                "change_24h_pct": None,
                "quote_volume_24h_usd": 0.0,
            }
            for sym in local_syms
        ]
        with self._lock:
            self._items = items
            self._by_symbol = {it["symbol"]: it for it in items}
        return items

    def is_valid_symbol(self, symbol: str) -> bool:
        sym = symbol.strip().upper()
        with self._lock:
            if self._by_symbol:
                return sym in self._by_symbol
        return bool(_SYMBOL_RE.match(sym))

    def has_perp(self, symbol: str) -> bool:
        sym = symbol.strip().upper()
        with self._lock:
            entry = self._by_symbol.get(sym)
        return bool(entry.get("has_perp")) if entry else False

    def search(self, query: str, *, limit: int = 15) -> list[dict[str, Any]]:
        q = query.strip().upper()
        with self._lock:
            pool = list(self._items)
        if not pool:
            pool = self._fallback_from_local()

        cached_set = set(list_cached_symbols("1d", self.market_data_dir))
        if not q:
            top = pool[:limit]
            return [{**it, "has_local_klines": it["symbol"] in cached_set} for it in top]

        scored: list[tuple[int, float, dict[str, Any]]] = []
        for it in pool:
            sym = str(it["symbol"]).upper()
            base = str(it.get("base_asset") or "").upper()
            if q == base or q == sym:
                rank = 0
            elif base.startswith(q) or sym.startswith(q):
                rank = 1
            elif q in sym:
                rank = 2
            else:
                continue
            scored.append((rank, -float(it.get("quote_volume_24h_usd") or 0.0), it))

        scored.sort(key=lambda row: (row[0], row[1]))
        return [
            {**row[2], "has_local_klines": row[2]["symbol"] in cached_set}
            for row in scored[:limit]
        ]


class OnDemandIngestionQueue:
    """Thread-safe deduplicated queue to ingest missing or stale 1d klines."""

    def __init__(
        self,
        *,
        market_data_dir: Path | None = None,
        proxy: str | None = None,
        json_fetcher: JsonFetcher | None = None,
        cooldown_sec: float = 600.0,
        timeout: float = 10.0,
    ) -> None:
        self.market_data_dir = Path(market_data_dir) if market_data_dir else MARKET_DATA_DIR
        self.proxy = _default_proxy(proxy)
        self._json_fetcher = json_fetcher
        self.cooldown_sec = cooldown_sec
        self.timeout = timeout

        self._lock = threading.Lock()
        self._queue: deque[str] = deque()
        self._queued_set: set[str] = set()
        self._last_synced: dict[str, float] = {}

    def _kline_path(self, symbol: str) -> Path:
        return self.market_data_dir / "klines" / "1d" / f"{symbol.strip().upper()}.csv"

    def _get_json(self, url: str, params: Mapping[str, Any] | None = None) -> Any:
        if self._json_fetcher is not None:
            return self._json_fetcher(url, params or {}, self.timeout, self.proxy)
        return get_json(url, params, timeout=self.timeout, proxy=self.proxy, max_retries=2, backoff_seconds=0.5)

    def needs_sync(self, symbol: str) -> bool:
        path = self._kline_path(symbol)
        if not path.is_file():
            return True
        candles = load_cache(path)
        if len(candles) < 60:
            return True
        age_sec = time.time() - (candles[-1].open_time_ms / 1000.0)
        return age_sec > 36 * 3600.0

    def is_queued(self, symbol: str) -> bool:
        sym = symbol.strip().upper()
        with self._lock:
            return sym in self._queued_set

    def enqueue(self, symbol: str, *, force: bool = False) -> bool:
        sym = symbol.strip().upper()
        if not sym:
            return False
        if not force and not self.needs_sync(sym):
            return False
        now = time.monotonic()
        with self._lock:
            if sym in self._queued_set:
                return False
            last = self._last_synced.get(sym)
            if not force and last is not None and (now - last) < self.cooldown_sec:
                return False
            self._queue.append(sym)
            self._queued_set.add(sym)
            return True

    def sync_symbol_now(self, symbol: str, *, limit: int = 365) -> int:
        sym = symbol.strip().upper()
        rows = self._get_json(
            f"{BINANCE_SPOT_URL}/api/v3/klines",
            {"symbol": sym, "interval": "1d", "limit": limit},
        )
        fetched = parse_candles(rows or [])
        if not fetched:
            return 0
        path = self._kline_path(sym)
        path.parent.mkdir(parents=True, exist_ok=True)
        existing = load_cache(path) if path.is_file() else []
        merged_map = {c.open_time_ms: c for c in existing}
        for c in fetched:
            merged_map[c.open_time_ms] = c
        merged = [merged_map[k] for k in sorted(merged_map)]
        write_cache(path, merged)
        with self._lock:
            self._last_synced[sym] = time.monotonic()
        return len(merged)

    def process_batch(
        self,
        *,
        extra_symbols: Sequence[str] = (),
        max_symbols: int = 5,
    ) -> dict[str, Any]:
        for sym in extra_symbols:
            self.enqueue(sym)

        targets: list[str] = []
        with self._lock:
            while self._queue and len(targets) < max_symbols:
                sym = self._queue.popleft()
                self._queued_set.discard(sym)
                targets.append(sym)

        synced: list[str] = []
        failed: list[str] = []
        for idx, sym in enumerate(targets):
            try:
                cnt = self.sync_symbol_now(sym)
                if cnt > 0:
                    synced.append(sym)
                else:
                    failed.append(sym)
            except Exception:
                failed.append(sym)
            if idx < len(targets) - 1:
                time.sleep(0.2)

        with self._lock:
            remaining = len(self._queue)
        return {"synced": synced, "failed": failed, "remaining": remaining}


class CoinQuantHubService:
    """Aggregates multi-module quant telemetry for watchlists and /coin/:symbol."""

    def __init__(
        self,
        *,
        market_data_dir: Path | None = None,
        scanner_data_dir: Path | None = None,
        catalog: SymbolCatalog | None = None,
        ingestion: OnDemandIngestionQueue | None = None,
        proxy: str | None = None,
        json_fetcher: JsonFetcher | None = None,
        timeout: float = 8.0,
    ) -> None:
        self.market_data_dir = Path(market_data_dir) if market_data_dir else MARKET_DATA_DIR
        self.scanner_data_dir = Path(scanner_data_dir) if scanner_data_dir else SCANNER_DATA_DIR
        self.proxy = _default_proxy(proxy)
        self._json_fetcher = json_fetcher
        self.timeout = timeout
        self.catalog = catalog or SymbolCatalog(
            market_data_dir=self.market_data_dir,
            proxy=self.proxy,
            json_fetcher=json_fetcher,
        )
        self.ingestion = ingestion or OnDemandIngestionQueue(
            market_data_dir=self.market_data_dir,
            proxy=self.proxy,
            json_fetcher=json_fetcher,
        )

        self._lock = threading.Lock()
        self._ticker_cache: tuple[float, dict[str, dict[str, Any]]] | None = None
        self._premium_cache: tuple[float, dict[str, dict[str, Any]]] | None = None
        self._funding_info_cache: tuple[float, dict[str, float]] | None = None
        self._deriv_cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._ticker_refreshing = False
        self._premium_refreshing = False

    def _get_json(self, url: str, params: Mapping[str, Any] | None = None) -> Any:
        if self._json_fetcher is not None:
            return self._json_fetcher(url, params or {}, self.timeout, self.proxy)
        return get_json(url, params, timeout=self.timeout, proxy=self.proxy, max_retries=2, backoff_seconds=0.5)

    def _refresh_tickers_sync(self) -> dict[str, dict[str, Any]]:
        rows = self._get_json(f"{BINANCE_SPOT_URL}/api/v3/ticker/24hr")
        mapping = {str(r["symbol"]): r for r in (rows or []) if isinstance(r, Mapping) and r.get("symbol")}
        with self._lock:
            self._ticker_cache = (time.monotonic(), mapping)
        return mapping

    def _refresh_premiums_sync(self) -> dict[str, dict[str, Any]]:
        intervals = self._funding_intervals()
        rows = self._get_json(f"{BINANCE_FAPI_URL}/fapi/v1/premiumIndex")
        mapping: dict[str, dict[str, Any]] = {}
        for row in rows or []:
            sym = row.get("symbol")
            if not sym:
                continue
            mark = _to_float(row.get("markPrice"))
            idx = _to_float(row.get("indexPrice"))
            rate = _to_float(row.get("lastFundingRate"))
            interval = intervals.get(sym, 8.0) or 8.0
            funding_8h = rate * (8.0 / interval) * 100.0 if rate is not None else None
            basis_bps = ((mark / idx - 1.0) * 10_000.0) if (mark and idx and idx > 0) else None
            mapping[str(sym)] = {
                "mark_price": mark,
                "index_price": idx,
                "funding_8h_pct": round(funding_8h, 4) if funding_8h is not None else None,
                "funding_interval_hours": interval,
                "basis_bps": round(basis_bps, 2) if basis_bps is not None else None,
                "next_funding_time_ms": int(row.get("nextFundingTime") or 0),
            }
        with self._lock:
            self._premium_cache = (time.monotonic(), mapping)
        return mapping

    def warm_market_quotes(self) -> dict[str, int]:
        t_cnt = 0
        p_cnt = 0
        try:
            t_cnt = len(self._refresh_tickers_sync())
        except Exception:
            pass
        try:
            p_cnt = len(self._refresh_premiums_sync())
        except Exception:
            pass
        return {"tickers": t_cnt, "premiums": p_cnt}

    def _cached_tickers(self, *, live: bool) -> dict[str, dict[str, Any]]:
        if not live:
            return {}
        now = time.monotonic()
        with self._lock:
            cached = self._ticker_cache
        if cached is not None:
            age = now - cached[0]
            if age < 60.0:
                return cached[1]
            if age < 900.0 and not os.environ.get("PYTEST_CURRENT_TEST"):
                with self._lock:
                    if not self._ticker_refreshing:
                        self._ticker_refreshing = True

                        def _bg() -> None:
                            try:
                                self._refresh_tickers_sync()
                            except Exception:
                                pass
                            finally:
                                with self._lock:
                                    self._ticker_refreshing = False

                        threading.Thread(target=_bg, name="cryptome-tickers-swr", daemon=True).start()
                return cached[1]
        try:
            return self._refresh_tickers_sync()
        except Exception:
            with self._lock:
                return self._ticker_cache[1] if self._ticker_cache else {}

    def _funding_intervals(self) -> dict[str, float]:
        now = time.monotonic()
        with self._lock:
            if self._funding_info_cache is not None and (now - self._funding_info_cache[0]) < 3600.0:
                return self._funding_info_cache[1]
        try:
            rows = self._get_json(f"{BINANCE_FAPI_URL}/fapi/v1/fundingInfo")
            mapping = {
                str(r["symbol"]): float(r.get("fundingIntervalHours") or 8.0)
                for r in (rows or [])
                if isinstance(r, Mapping) and r.get("symbol")
            }
            with self._lock:
                self._funding_info_cache = (now, mapping)
            return mapping
        except Exception:
            with self._lock:
                return self._funding_info_cache[1] if self._funding_info_cache else {}

    def _cached_premiums(self, *, live: bool) -> dict[str, dict[str, Any]]:
        if not live:
            return {}
        now = time.monotonic()
        with self._lock:
            cached = self._premium_cache
        if cached is not None:
            age = now - cached[0]
            if age < 60.0:
                return cached[1]
            if age < 900.0 and not os.environ.get("PYTEST_CURRENT_TEST"):
                with self._lock:
                    if not self._premium_refreshing:
                        self._premium_refreshing = True

                        def _bg() -> None:
                            try:
                                self._refresh_premiums_sync()
                            except Exception:
                                pass
                            finally:
                                with self._lock:
                                    self._premium_refreshing = False

                        threading.Thread(target=_bg, name="cryptome-prem-swr", daemon=True).start()
                return cached[1]
        try:
            return self._refresh_premiums_sync()
        except Exception:
            with self._lock:
                return self._premium_cache[1] if self._premium_cache else {}

    def _load_latest_scanner_map(self) -> tuple[str | None, dict[str, dict[str, Any]]]:
        path = self.scanner_data_dir / "latest_scan.json"
        if not path.is_file():
            return (None, {})
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            as_of = raw.get("end_utc") or raw.get("scan_started_utc")
            mapping = {
                str(c["symbol"]).upper(): c
                for c in (raw.get("candidates") or [])
                if isinstance(c, Mapping) and c.get("symbol")
            }
            return (as_of, mapping)
        except Exception:
            return (None, {})

    def get_watchlist_quotes(
        self,
        symbols: Sequence[str],
        *,
        live: bool = True,
    ) -> list[dict[str, Any]]:
        if not symbols:
            return []
        tickers = self._cached_tickers(live=live)
        premiums = self._cached_premiums(live=live)
        _, scanner_map = self._load_latest_scanner_map()

        items: list[dict[str, Any]] = []
        for raw_sym in symbols:
            sym = raw_sym.strip().upper()
            asset = sym[:-4] if sym.endswith("USDT") else sym
            candles, _ = load_symbol_candles(
                sym,
                interval="1d",
                limit=210,
                allow_network=False,
                market_data_dir=self.market_data_dir,
            )
            t = tickers.get(sym) or {}
            live_price = _to_float(t.get("lastPrice"))
            price = live_price if (live_price and live_price > 0) else (candles[-1].close if candles else None)
            chg_24h = _to_float(t.get("priceChangePercent"))
            vol_24h = _to_float(t.get("quoteVolume"))

            chg_7d = None
            if len(candles) >= 8 and candles[-8].close > 0 and price is not None:
                chg_7d = round((price / candles[-8].close - 1.0) * 100.0, 2)

            sma50 = _compute_sma(candles, 50)
            sma200 = _compute_sma(candles, 200)
            vs_sma50 = round((price / sma50 - 1.0) * 100.0, 2) if (price and sma50 and sma50 > 0) else None
            t_code, t_label, t_tone = _trend_state(price, sma50, sma200)

            prem = premiums.get(sym) or {}
            scan_row = scanner_map.get(sym)
            scanner_hit = None
            if scan_row is not None:
                vetos = scan_row.get("veto") or []
                blocking = [v.get("code") for v in vetos if v.get("status") == "triggered"]
                scanner_hit = {
                    "tier": scan_row.get("tier"),
                    "score_text": scan_row.get("score_text") or f"{scan_row.get('score', 0)}/5",
                    "passed_all_veto": len(blocking) == 0,
                }

            items.append(
                {
                    "symbol": sym,
                    "asset": asset,
                    "price": price,
                    "change_24h_pct": round(chg_24h, 2) if chg_24h is not None else None,
                    "change_7d_pct": chg_7d,
                    "quote_volume_24h_usd": vol_24h,
                    "funding_8h_pct": prem.get("funding_8h_pct"),
                    "basis_bps": prem.get("basis_bps"),
                    "trend_state": t_code,
                    "trend_label": t_label,
                    "trend_tone": t_tone,
                    "vs_sma50_pct": vs_sma50,
                    "scanner_hit": scanner_hit,
                    "has_local_klines": len(candles) >= 30,
                }
            )
        return items

    def _filter_coin_news(
        self,
        asset: str,
        overview_service: MarketOverviewService | None,
    ) -> list[dict[str, Any]]:
        if overview_service is None:
            return []
        try:
            news_res = overview_service.get_news(live=False, limit=80)
            items = news_res.get("items") or []
        except Exception:
            return []

        aliases = _COIN_ALIASES.get(asset.upper(), (asset.lower(),))
        pattern = re.compile(
            r"(?<![a-z0-9])(" + "|".join(re.escape(a) for a in aliases) + r")(?![a-z0-9])",
            re.IGNORECASE,
        )
        matched: list[dict[str, Any]] = []
        for item in items:
            haystack = f"{item.get('title', '')} {item.get('summary', '')}"
            # For CJK aliases, word-boundary regex still matches; check substring for CJK terms too
            if pattern.search(haystack) or any(
                ord(ch) > 127 and alias in haystack.lower()
                for alias in aliases
                for ch in alias
            ):
                matched.append(item)
            if len(matched) >= 12:
                break
        return matched

    def get_coin_live_derivatives(
        self,
        symbol: str,
        *,
        live: bool = True,
        chg_24h: float | None = None,
    ) -> dict[str, Any]:
        sym = symbol.strip().upper()
        tickers = self._cached_tickers(live=live)
        premiums = self._cached_premiums(live=live)
        prem = premiums.get(sym)
        has_perp = bool(prem) or self.catalog.has_perp(sym)
        if chg_24h is None:
            chg_24h = _to_float((tickers.get(sym) or {}).get("priceChangePercent"))

        now = time.monotonic()
        with self._lock:
            cached_d = self._deriv_cache.get(sym)
        if cached_d is not None and (now - cached_d[0]) < 90.0:
            return dict(cached_d[1])

        derivatives: dict[str, Any] = {
            "has_perp": has_perp,
            "live_ratios_loaded": False,
            "funding_8h_pct": prem.get("funding_8h_pct") if prem else None,
            "funding_ann_pct": round(prem["funding_8h_pct"] * 3.0 * 365.0, 2)
            if prem and prem.get("funding_8h_pct") is not None
            else None,
            "basis_bps": prem.get("basis_bps") if prem else None,
            "oi_usd": None,
            "oi_change_24h_pct": None,
            "oi_quadrant": classify_oi_quadrant(None, None),
            "top_position_ratio": None,
            "top_pos_long_pct": None,
            "top_pos_short_pct": None,
            "global_account_ratio": None,
            "global_long_account_pct": None,
            "global_short_account_pct": None,
            "taker_buy_sell_ratio": None,
            "taker_buy_pct": None,
            "carry_opportunity": None,
        }

        if live and has_perp:
            def _fetch_oi():
                return self._get_json(
                    f"{BINANCE_FAPI_URL}/futures/data/openInterestHist",
                    {"symbol": sym, "period": "1h", "limit": 25},
                )

            def _fetch_ls_global():
                return self._get_json(
                    f"{BINANCE_FAPI_URL}/futures/data/globalLongShortAccountRatio",
                    {"symbol": sym, "period": "1h", "limit": 2},
                )

            def _fetch_ls_top():
                return self._get_json(
                    f"{BINANCE_FAPI_URL}/futures/data/topLongShortPositionRatio",
                    {"symbol": sym, "period": "1h", "limit": 2},
                )

            def _fetch_taker():
                return self._get_json(
                    f"{BINANCE_FAPI_URL}/futures/data/takerlongshortRatio",
                    {"symbol": sym, "period": "1h", "limit": 2},
                )

            with ThreadPoolExecutor(max_workers=4) as pool:
                f_oi = pool.submit(_fetch_oi)
                f_gl = pool.submit(_fetch_ls_global)
                f_tp = pool.submit(_fetch_ls_top)
                f_tk = pool.submit(_fetch_taker)
                try:
                    oi_rows = [r for r in (f_oi.result() or []) if _to_float(r.get("sumOpenInterestValue")) is not None]
                    if oi_rows:
                        latest = oi_rows[-1]
                        oi_now = float(latest["sumOpenInterestValue"])
                        oi_chg = None
                        if len(oi_rows) >= 2:
                            latest_ms = int(latest["timestamp"])
                            target_ms = latest_ms - 24 * 3_600_000
                            base = min(oi_rows, key=lambda r: abs(int(r["timestamp"]) - target_ms))
                            oi_then = float(base["sumOpenInterestValue"])
                            if oi_then > 0 and (latest_ms - int(base["timestamp"])) >= 18 * 3_600_000:
                                oi_chg = round((oi_now / oi_then - 1.0) * 100.0, 2)
                        derivatives["oi_usd"] = oi_now
                        derivatives["oi_change_24h_pct"] = oi_chg
                        derivatives["oi_quadrant"] = classify_oi_quadrant(chg_24h, oi_chg)
                except Exception:
                    pass
                try:
                    gl_last = (f_gl.result() or [{}])[-1]
                    derivatives["global_account_ratio"] = _to_float(gl_last.get("longShortRatio"))
                    if _to_float(gl_last.get("longAccount")) is not None:
                        derivatives["global_long_account_pct"] = round(float(gl_last["longAccount"]) * 100.0, 2)
                        derivatives["global_short_account_pct"] = round(float(gl_last["shortAccount"]) * 100.0, 2)
                except Exception:
                    pass
                try:
                    tp_last = (f_tp.result() or [{}])[-1]
                    derivatives["top_position_ratio"] = _to_float(tp_last.get("longShortRatio"))
                    if _to_float(tp_last.get("longAccount")) is not None:
                        derivatives["top_pos_long_pct"] = round(float(tp_last["longAccount"]) * 100.0, 2)
                        derivatives["top_pos_short_pct"] = round(float(tp_last["shortAccount"]) * 100.0, 2)
                except Exception:
                    pass
                try:
                    tk_last = (f_tk.result() or [{}])[-1]
                    derivatives["taker_buy_sell_ratio"] = _to_float(tk_last.get("buySellRatio"))
                    bv = _to_float(tk_last.get("buyVol"))
                    sv = _to_float(tk_last.get("sellVol"))
                    if bv is not None and sv is not None and (bv + sv) > 0:
                        derivatives["taker_buy_pct"] = round(bv / (bv + sv) * 100.0, 2)
                except Exception:
                    pass
            derivatives["live_ratios_loaded"] = True

        try:
            from projects.funding_carry.service import compute_opportunities

            opps = compute_opportunities(symbols=(sym,), allow_live_premium=False)
            rows = opps.get("opportunities") or []
            if rows:
                derivatives["carry_opportunity"] = rows[0]
        except Exception:
            pass

        if live and has_perp:
            with self._lock:
                self._deriv_cache[sym] = (time.monotonic(), dict(derivatives))
        return derivatives

    def get_coin_hub(
        self,
        symbol: str,
        *,
        live: bool = True,
        overview_service: MarketOverviewService | None = None,
        allow_immediate_kline_sync: bool = True,
        include_live_derivatives: bool = False,
    ) -> dict[str, Any]:
        sym = symbol.strip().upper()
        asset = sym[:-4] if sym.endswith("USDT") else sym

        candles, _ = load_symbol_candles(
            sym,
            interval="1d",
            limit=240,
            allow_network=False,
            market_data_dir=self.market_data_dir,
        )
        queued_for_sync = False
        if len(candles) < 30 and live:
            if allow_immediate_kline_sync:
                try:
                    synced_cnt = self.ingestion.sync_symbol_now(sym, limit=300)
                    if synced_cnt > 0:
                        candles, _ = load_symbol_candles(
                            sym,
                            interval="1d",
                            limit=240,
                            allow_network=False,
                            market_data_dir=self.market_data_dir,
                        )
                except Exception:
                    queued_for_sync = self.ingestion.enqueue(sym)
            else:
                queued_for_sync = self.ingestion.enqueue(sym)

        tickers = self._cached_tickers(live=live)
        premiums = self._cached_premiums(live=live)
        t = tickers.get(sym) or {}
        live_price = _to_float(t.get("lastPrice"))
        price = live_price if (live_price and live_price > 0) else (candles[-1].close if candles else None)
        chg_24h = _to_float(t.get("priceChangePercent"))
        high_24h = _to_float(t.get("highPrice"))
        low_24h = _to_float(t.get("lowPrice"))
        vol_24h = _to_float(t.get("quoteVolume"))

        chg_7d = round((price / candles[-8].close - 1.0) * 100.0, 2) if (price and len(candles) >= 8 and candles[-8].close > 0) else None
        chg_30d = round((price / candles[-31].close - 1.0) * 100.0, 2) if (price and len(candles) >= 31 and candles[-31].close > 0) else None

        btc_candles, _ = load_symbol_candles("BTCUSDT", interval="1d", limit=35, allow_network=False, market_data_dir=self.market_data_dir)
        btc_live = _to_float((tickers.get("BTCUSDT") or {}).get("lastPrice")) or (btc_candles[-1].close if btc_candles else None)
        btc_7d = ((btc_live / btc_candles[-8].close - 1.0) * 100.0) if (btc_live and len(btc_candles) >= 8 and btc_candles[-8].close > 0) else None
        btc_30d = ((btc_live / btc_candles[-31].close - 1.0) * 100.0) if (btc_live and len(btc_candles) >= 31 and btc_candles[-31].close > 0) else None

        vs_btc_7d = round(chg_7d - btc_7d, 2) if (chg_7d is not None and btc_7d is not None) else None
        vs_btc_30d = round(chg_30d - btc_30d, 2) if (chg_30d is not None and btc_30d is not None) else None

        sma50 = _compute_sma(candles, 50)
        sma200 = _compute_sma(candles, 200)
        vs_sma50 = round((price / sma50 - 1.0) * 100.0, 2) if (price and sma50 and sma50 > 0) else None
        vs_sma200 = round((price / sma200 - 1.0) * 100.0, 2) if (price and sma200 and sma200 > 0) else None
        t_code, t_label, t_tone = _trend_state(price, sma50, sma200)

        spot = {
            "price": price,
            "change_24h_pct": round(chg_24h, 2) if chg_24h is not None else None,
            "change_7d_pct": chg_7d,
            "change_30d_pct": chg_30d,
            "high_24h": high_24h,
            "low_24h": low_24h,
            "quote_volume_24h_usd": vol_24h,
            "vs_btc_7d_pp": vs_btc_7d,
            "vs_btc_30d_pp": vs_btc_30d,
            "sma50": round(sma50, 6) if sma50 is not None else None,
            "sma200": round(sma200, 6) if sma200 is not None else None,
            "vs_sma50_pct": vs_sma50,
            "vs_sma200_pct": vs_sma200,
            "trend_state": t_code,
            "trend_label": t_label,
            "trend_tone": t_tone,
            "candles": [
                {
                    "time": c.open_time_ms // 1000,
                    "open_time_ms": c.open_time_ms,
                    "open": c.open,
                    "high": c.high,
                    "low": c.low,
                    "close": c.close,
                    "volume": c.volume,
                    "quote_volume": c.quote_volume,
                }
                for c in candles[-180:]
            ],
        }

        # TA analysis (reuse single_coin_ta when local klines exist)
        ta: dict[str, Any] = {"available": False, "donchian": None, "price_action": None}
        if candles:
            try:
                from projects.single_coin_ta import strategies as ta_strategies

                donchian = ta_strategies.analyze_symbol(
                    sym, strategy_id="donchian_v01", limit=180, allow_network=False
                )
                pa = ta_strategies.analyze_symbol(
                    sym, strategy_id="price_action_v02", limit=180, allow_network=False
                )
                ta = {
                    "available": True,
                    "donchian": {
                        "signal": donchian.get("signal"),
                        "overlays": donchian.get("overlays"),
                        "plan": donchian.get("plan"),
                    },
                    "price_action": {
                        "signal": pa.get("signal"),
                        "overlays": pa.get("overlays"),
                    },
                }
            except Exception:
                ta = {"available": False, "donchian": None, "price_action": None}

        # Scanner diagnostics
        as_of_utc, scanner_map = self._load_latest_scanner_map()
        scan_row = scanner_map.get(sym)
        if scan_row is not None:
            scanner = {
                "in_latest_candidates": True,
                "as_of_utc": as_of_utc,
                "tier": scan_row.get("tier"),
                "score": scan_row.get("score"),
                "score_text": scan_row.get("score_text") or f"{scan_row.get('score', 0)}/5",
                "data_quality": scan_row.get("data_quality"),
                "conditions": scan_row.get("conditions") or [],
                "veto": scan_row.get("veto") or [],
                "distribution_signals": scan_row.get("distribution_signals") or [],
            }
        else:
            quick_checks = [
                {
                    "label": "24h 成交额 ≥ $5M",
                    "passed": (vol_24h or 0.0) >= 5_000_000.0,
                    "value_text": f"${vol_24h / 1e6:.1f}M" if vol_24h is not None else "-",
                },
                {
                    "label": "站上 50 日均线",
                    "passed": (vs_sma50 or -1.0) >= 0.0 if vs_sma50 is not None else False,
                    "value_text": f"{vs_sma50:+.2f}%" if vs_sma50 is not None else "-",
                },
                {
                    "label": "7 日跑赢 BTC",
                    "passed": (vs_btc_7d or -1.0) >= 0.0 if vs_btc_7d is not None else False,
                    "value_text": f"{vs_btc_7d:+.2f}pp" if vs_btc_7d is not None else "-",
                },
            ]
            scanner = {
                "in_latest_candidates": False,
                "as_of_utc": as_of_utc,
                "quick_checks": quick_checks,
            }

        # Derivatives & funding carry (fast cached path by default; slow 4-API ratios fetched progressively)
        if include_live_derivatives:
            derivatives = self.get_coin_live_derivatives(sym, live=live, chg_24h=chg_24h)
        else:
            prem = premiums.get(sym)
            has_perp = bool(prem) or self.catalog.has_perp(sym)
            with self._lock:
                cached_d = self._deriv_cache.get(sym)
            if cached_d is not None and (time.monotonic() - cached_d[0]) < 90.0:
                derivatives = dict(cached_d[1])
            else:
                derivatives = {
                    "has_perp": has_perp,
                    "live_ratios_loaded": False,
                    "funding_8h_pct": prem.get("funding_8h_pct") if prem else None,
                    "funding_ann_pct": round(prem["funding_8h_pct"] * 3.0 * 365.0, 2)
                    if prem and prem.get("funding_8h_pct") is not None
                    else None,
                    "basis_bps": prem.get("basis_bps") if prem else None,
                    "oi_usd": None,
                    "oi_change_24h_pct": None,
                    "oi_quadrant": classify_oi_quadrant(None, None),
                    "top_position_ratio": None,
                    "top_pos_long_pct": None,
                    "top_pos_short_pct": None,
                    "global_account_ratio": None,
                    "global_long_account_pct": None,
                    "global_short_account_pct": None,
                    "taker_buy_sell_ratio": None,
                    "taker_buy_pct": None,
                    "carry_opportunity": None,
                }
                try:
                    from projects.funding_carry.service import compute_opportunities

                    opps = compute_opportunities(symbols=(sym,), allow_live_premium=False)
                    rows = opps.get("opportunities") or []
                    if rows:
                        derivatives["carry_opportunity"] = rows[0]
                except Exception:
                    pass

        news = self._filter_coin_news(asset, overview_service)
        return {
            "meta": {
                "symbol": sym,
                "asset": asset,
                "has_local_klines": len(candles) >= 30,
                "has_perp": bool(derivatives.get("has_perp")),
                "queued_for_sync": queued_for_sync or self.ingestion.is_queued(sym),
                "updated_at": _now_iso(),
            },
            "spot": spot,
            "ta": ta,
            "scanner": scanner,
            "derivatives": derivatives,
            "news": news,
        }
