from __future__ import annotations

import csv
from pathlib import Path

import pytest

from crypto_core.auth_store import AuthStore
from crypto_core.coin_hub import (
    CoinQuantHubService,
    OnDemandIngestionQueue,
    SymbolCatalog,
)
from crypto_core.models import DAY_MS


def _write_1d_csv(market_dir: Path, symbol: str, closes: list[float]) -> None:
    kdir = market_dir / "klines" / "1d"
    kdir.mkdir(parents=True, exist_ok=True)
    start_ms = 1_700_000_000_000
    with (kdir / f"{symbol}.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["open_time_ms", "open", "high", "low", "close", "volume", "quote_volume"])
        for i, close in enumerate(closes):
            t = start_ms + i * DAY_MS
            writer.writerow([t, close * 0.99, close * 1.01, close * 0.98, close, 100.0, 100.0 * close])


def test_auth_store_watchlist_crud_and_limits(tmp_path: Path) -> None:
    store = AuthStore(tmp_path / "users.db")
    local = store.ensure_local_user()
    assert local.id == "local"

    assert store.normalize_symbol("sol") == "SOLUSDT"
    assert store.normalize_symbol("eth/usdt") == "ETHUSDT"

    item1 = store.add_watchlist_symbol("local", "sol", note="重点", max_items=2)
    assert item1["symbol"] == "SOLUSDT"
    store.add_watchlist_symbol("local", "BTCUSDT", max_items=2)
    with pytest.raises(ValueError):
        store.add_watchlist_symbol("local", "ETHUSDT", max_items=2)

    u2 = store.upsert_oauth_user(provider="email", provider_uid="u2@x.com", display_name="U2", email="u2@x.com")
    store.add_watchlist_symbol(u2.id, "PEPE")
    assert store.list_all_watched_symbols() == ["BTCUSDT", "PEPEUSDT", "SOLUSDT"]

    assert store.remove_watchlist_symbol("local", "SOLUSDT") is True
    assert store.remove_watchlist_symbol("local", "SOLUSDT") is False
    assert [i["symbol"] for i in store.list_watchlist("local")] == ["BTCUSDT"]


def test_symbol_catalog_ingestion_and_coin_hub(tmp_path: Path) -> None:
    market_dir = tmp_path / "market"
    scanner_dir = tmp_path / "scanner"
    _write_1d_csv(market_dir, "BTCUSDT", [40_000.0 + i * 50.0 for i in range(210)])

    def mock_json(url: str, params: dict, timeout: float, proxy: str | None):
        if "exchangeInfo" in url:
            return {
                "symbols": [
                    {"symbol": "BTCUSDT", "baseAsset": "BTC", "quoteAsset": "USDT", "status": "TRADING", "isSpotTradingAllowed": True},
                    {"symbol": "SOLUSDT", "baseAsset": "SOL", "quoteAsset": "USDT", "status": "TRADING", "isSpotTradingAllowed": True},
                    {"symbol": "USDCUSDT", "baseAsset": "USDC", "quoteAsset": "USDT", "status": "TRADING", "isSpotTradingAllowed": True},
                    {"symbol": "BTCUPUSDT", "baseAsset": "BTCUP", "quoteAsset": "USDT", "status": "TRADING", "isSpotTradingAllowed": True},
                ]
            }
        if "ticker/24hr" in url:
            return [
                {"symbol": "BTCUSDT", "lastPrice": "50500", "priceChangePercent": "1.8", "highPrice": "51000", "lowPrice": "49500", "quoteVolume": "1500000000"},
                {"symbol": "SOLUSDT", "lastPrice": "160", "priceChangePercent": "4.2", "highPrice": "165", "lowPrice": "152", "quoteVolume": "500000000"},
            ]
        if "premiumIndex" in url:
            return [
                {"symbol": "BTCUSDT", "markPrice": "50510", "indexPrice": "50500", "lastFundingRate": "0.0001", "nextFundingTime": 1_700_000_000_000},
                {"symbol": "SOLUSDT", "markPrice": "160.1", "indexPrice": "160.0", "lastFundingRate": "0.0002", "nextFundingTime": 1_700_000_000_000},
            ]
        if "klines" in url:
            sym = params.get("symbol")
            return [
                [1_700_000_000_000 + i * DAY_MS, "100", "105", "98", str(100 + i * 0.5), "50", "0", "5000"]
                for i in range(90)
            ] if sym == "SOLUSDT" else []
        if "openInterestHist" in url:
            return [
                {"timestamp": 1_700_000_000_000, "sumOpenInterestValue": "300000000"},
                {"timestamp": 1_700_000_000_000 + 24 * 3_600_000, "sumOpenInterestValue": "330000000"},
            ]
        if "globalLongShortAccountRatio" in url:
            return [{"longAccount": "0.58", "shortAccount": "0.42", "longShortRatio": "1.38"}]
        if "topLongShortPositionRatio" in url:
            return [{"longAccount": "0.64", "shortAccount": "0.36", "longShortRatio": "1.78"}]
        if "takerlongshortRatio" in url:
            return [{"buySellRatio": "1.18", "buyVol": "118", "sellVol": "100"}]
        raise AssertionError(url)

    catalog = SymbolCatalog(market_data_dir=market_dir, json_fetcher=mock_json)
    synced = catalog.sync(allow_network=True)
    syms = [it["symbol"] for it in synced]
    assert syms == ["BTCUSDT", "SOLUSDT"]  # USDC & BTCUP filtered out
    assert catalog.is_valid_symbol("SOLUSDT") is True
    assert catalog.is_valid_symbol("FAKECOINUSDT") is False

    hits = catalog.search("sol")
    assert hits[0]["symbol"] == "SOLUSDT"
    assert hits[0]["has_perp"] is True

    queue = OnDemandIngestionQueue(market_data_dir=market_dir, json_fetcher=mock_json)
    assert queue.enqueue("SOLUSDT") is True
    assert queue.enqueue("SOLUSDT") is False  # deduplicated
    batch_res = queue.process_batch(max_symbols=5)
    assert batch_res["synced"] == ["SOLUSDT"]
    assert (market_dir / "klines" / "1d" / "SOLUSDT.csv").is_file()

    hub = CoinQuantHubService(
        market_data_dir=market_dir,
        scanner_data_dir=scanner_dir,
        catalog=catalog,
        ingestion=queue,
        json_fetcher=mock_json,
    )
    quotes = hub.get_watchlist_quotes(["BTCUSDT", "SOLUSDT"], live=True)
    assert len(quotes) == 2
    assert quotes[1]["funding_8h_pct"] is not None

    sol_hub = hub.get_coin_hub("SOLUSDT", live=True, allow_immediate_kline_sync=False, include_live_derivatives=True)
    assert sol_hub["meta"]["symbol"] == "SOLUSDT"
    assert sol_hub["meta"]["has_local_klines"] is True
    assert sol_hub["derivatives"]["oi_quadrant"]["code"] == "long_build"
    assert sol_hub["derivatives"]["live_ratios_loaded"] is True
    assert len(sol_hub["spot"]["candles"]) == 90

    # Fast hub path (default include_live_derivatives=False) uses cached/fast path
    fast_btc = hub.get_coin_hub("BTCUSDT", live=True, allow_immediate_kline_sync=False)
    assert fast_btc["meta"]["symbol"] == "BTCUSDT"
    derivs = hub.get_coin_live_derivatives("SOLUSDT", live=True)
    assert derivs["oi_quadrant"]["code"] == "long_build"

    # Pure offline mode must never hit network
    offline_hub = CoinQuantHubService(
        market_data_dir=market_dir,
        scanner_data_dir=scanner_dir,
        catalog=SymbolCatalog(market_data_dir=market_dir),
        ingestion=OnDemandIngestionQueue(market_data_dir=market_dir),
        json_fetcher=lambda *a, **k: (_ for _ in ()).throw(AssertionError("no network")),
    )
    off = offline_hub.get_coin_hub("BTCUSDT", live=False)
    assert off["spot"]["price"] is not None
