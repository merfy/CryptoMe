from __future__ import annotations

import csv
from pathlib import Path

from crypto_core.market_overview import (
    CORE_SYMBOLS,
    MarketOverviewService,
    classify_oi_quadrant,
    compute_coinbase_premium,
    compute_market_regime,
    parse_feed_xml,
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


def test_coinbase_premium_and_oi_quadrant() -> None:
    pos = compute_coinbase_premium(100_120.0, 100_000.0)
    assert pos["premium_bps"] == 12.0
    assert pos["tone"] == "pos"
    assert "买盘" in pos["label"]

    neg = compute_coinbase_premium(99_850.0, 100_000.0)
    assert neg["premium_bps"] == -15.0
    assert neg["tone"] == "neg"

    assert classify_oi_quadrant(3.2, 5.1)["code"] == "long_build"
    assert classify_oi_quadrant(2.1, -4.0)["code"] == "short_cover"
    assert classify_oi_quadrant(-2.5, 6.0)["code"] == "short_build"
    assert classify_oi_quadrant(-4.2, -7.0)["code"] == "long_unwind"
    assert classify_oi_quadrant(None, 2.0)["code"] == "unknown"


def test_parse_rss_and_atom_and_dedup() -> None:
    rss_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">
      <channel>
        <item>
          <title>BlackRock Bitcoin ETF Sees $500M Net Inflow</title>
          <link>https://example.com/etf-inflow</link>
          <pubDate>Tue, 08 Dec 2026 12:00:00 +0000</pubDate>
          <description><![CDATA[<p>Strong institutional demand pushed spot ETF inflows higher.</p>]]></description>
        </item>
      </channel>
    </rss>"""
    atom_xml = """<?xml version="1.0" encoding="utf-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry>
        <title>美联储鲍威尔暗示明年降息路径谨慎</title>
        <link href="https://example.com/fed-zh" rel="alternate" />
        <updated>2026-12-08T13:00:00Z</updated>
        <summary>最新宏观利率讲话引发比特币波动。</summary>
      </entry>
    </feed>"""

    en_items = parse_feed_xml(rss_xml, source="CoinDesk", lang="en")
    assert len(en_items) == 1
    assert en_items[0]["category"] == "etf"
    assert en_items[0]["important"] is True
    assert "<p>" not in en_items[0]["summary"]

    zh_items = parse_feed_xml(atom_xml, source="PANews", lang="zh")
    assert len(zh_items) == 1
    assert zh_items[0]["category"] == "macro"
    assert zh_items[0]["important"] is True


def test_compute_market_regime_states() -> None:
    bull = compute_market_regime(
        btc_coin={"trend_state": "bull", "vs_sma50_pct": 8.0, "vs_sma200_pct": 22.0, "funding_8h_pct": 0.01, "oi_change_24h_pct": 4.0},
        breadth={"adv_ratio_pct": 72.0, "strong_gainers_5pct": 18},
        macro={"stablecoins": {"change_7d_pct": 1.2}, "fear_greed": {"value": 64}},
        btc_deriv={"taker_buy_sell_ratio": 1.15},
        coinbase_btc={"premium_bps": 9.0},
    )
    assert bull["code"] == "bull_trend"
    assert bull["score"] >= 5

    panic = compute_market_regime(
        btc_coin={"trend_state": "bear", "vs_sma50_pct": -12.0, "vs_sma200_pct": -20.0, "funding_8h_pct": -0.02, "oi_change_24h_pct": -6.0},
        breadth={"adv_ratio_pct": 25.0, "strong_gainers_5pct": 1},
        macro={"stablecoins": {"change_7d_pct": 0.1}, "fear_greed": {"value": 12}},
        btc_deriv={"taker_buy_sell_ratio": 0.85},
        coinbase_btc={"premium_bps": 0.0},
    )
    assert panic["code"] in {"defensive", "panic_watch"}

    overheated = compute_market_regime(
        btc_coin={"trend_state": "pullback", "vs_sma50_pct": -1.0, "vs_sma200_pct": 4.0, "funding_8h_pct": 0.08, "oi_change_24h_pct": 9.0},
        breadth={"adv_ratio_pct": 49.0, "strong_gainers_5pct": 3},
        macro={"stablecoins": {"change_7d_pct": 0.0}, "fear_greed": {"value": 86}},
        btc_deriv={"taker_buy_sell_ratio": 1.0},
        coinbase_btc={"premium_bps": -1.0},
    )
    assert overheated["factors"][3]["tone"] == "warn"
    assert overheated["factors"][4]["score"] == -1


def test_overview_service_graceful_degradation_and_offline(tmp_path: Path) -> None:
    market_dir = tmp_path / "market"
    scanner_dir = tmp_path / "scanner"
    for sym in CORE_SYMBOLS:
        _write_1d_csv(market_dir, sym, [100.0 + i * 0.5 for i in range(210)])
    _write_1d_csv(market_dir, "LINKUSDT", [10.0 + i * 0.2 for i in range(210)])

    def mock_json(url: str, params: dict, timeout: float, proxy: str | None):
        if "ticker/24hr" in url:
            return [
                {"symbol": "BTCUSDT", "lastPrice": "50000", "priceChangePercent": "2.5", "highPrice": "50500", "lowPrice": "48500", "quoteVolume": "2000000000"},
                {"symbol": "ETHUSDT", "lastPrice": "3000", "priceChangePercent": "3.1", "highPrice": "3050", "lowPrice": "2900", "quoteVolume": "900000000"},
                {"symbol": "SOLUSDT", "lastPrice": "150", "priceChangePercent": "5.5", "highPrice": "155", "lowPrice": "140", "quoteVolume": "400000000"},
                {"symbol": "BNBUSDT", "lastPrice": "600", "priceChangePercent": "1.2", "highPrice": "610", "lowPrice": "590", "quoteVolume": "200000000"},
                {"symbol": "XRPUSDT", "lastPrice": "2.1", "priceChangePercent": "-0.8", "highPrice": "2.2", "lowPrice": "2.05", "quoteVolume": "300000000"},
                {"symbol": "ETHBTC", "lastPrice": "0.06", "priceChangePercent": "0.6"},
                {"symbol": "SOLBTC", "lastPrice": "0.003", "priceChangePercent": "2.9"},
            ]
        if "klines" in url:
            return [[1_700_000_000_000 + i * 14_400_000, "1", "2", "1", str(100 + i), "10", "0", "1000"] for i in range(10)]
        if "fundingInfo" in url:
            return [{"symbol": "SOLUSDT", "fundingIntervalHours": 4}]
        if "premiumIndex" in url:
            return [
                {"symbol": "BTCUSDT", "markPrice": "50020", "indexPrice": "50000", "lastFundingRate": "0.0001", "nextFundingTime": 1_700_000_000_000},
                {"symbol": "SOLUSDT", "markPrice": "150.1", "indexPrice": "150.0", "lastFundingRate": "0.0001", "nextFundingTime": 1_700_000_000_000},
            ]
        if "openInterestHist" in url:
            return [
                {"timestamp": 1_700_000_000_000, "sumOpenInterestValue": "1000000000"},
                {"timestamp": 1_700_000_000_000 + 24 * 3_600_000, "sumOpenInterestValue": "1050000000"},
            ]
        if "globalLongShortAccountRatio" in url:
            return [{"longAccount": "0.60", "shortAccount": "0.40", "longShortRatio": "1.50", "timestamp": 1_700_000_000_000}]
        if "topLongShortPositionRatio" in url:
            return [{"longAccount": "0.66", "shortAccount": "0.34", "longShortRatio": "1.94", "timestamp": 1_700_000_000_000}]
        if "topLongShortAccountRatio" in url:
            return [{"longAccount": "0.62", "shortAccount": "0.38", "longShortRatio": "1.63", "timestamp": 1_700_000_000_000}]
        if "takerlongshortRatio" in url:
            return [{"buySellRatio": "1.12", "buyVol": "112", "sellVol": "100", "timestamp": 1_700_000_000_000}]
        if "coinbase.com" in url:
            return {"price": "50050" if "BTC-USD" in url else "3002"}
        if "coingecko.com" in url:
            raise RuntimeError("CoinGecko rate limited")
        if "alternative.me" in url:
            return {"data": [{"value": "45", "value_classification": "Neutral", "timestamp": "1700000000"}]}
        if "stablecoins.llama.fi" in url:
            return {
                "peggedAssets": [
                    {
                        "symbol": "USDT",
                        "pegType": "peggedUSD",
                        "circulating": {"peggedUSD": 120e9},
                        "circulatingPrevWeek": {"peggedUSD": 119e9},
                        "circulatingPrevMonth": {"peggedUSD": 116e9},
                    }
                ]
            }
        raise AssertionError(f"Unexpected URL: {url}")

    def mock_text(url: str, timeout: float, proxy: str | None) -> str:
        if "coindesk" in url:
            raise RuntimeError("RSS timeout")
        return """<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0"><channel><item>
          <title>Binance Launches New BTC Futures Pair</title>
          <link>https://example.com/news-1</link>
          <pubDate>Tue, 08 Dec 2026 12:00:00 +0000</pubDate>
        </item></channel></rss>"""

    svc = MarketOverviewService(
        market_data_dir=market_dir,
        scanner_data_dir=scanner_dir,
        json_fetcher=mock_json,
        text_fetcher=mock_text,
    )
    res = svc.get_overview(live=True, refresh=True)
    assert len(res["core_coins"]) == 5
    assert "coingecko_global" in res["degraded_sources"]
    assert "rss:CoinDesk" in res["degraded_sources"]

    sol = next(c for c in res["core_coins"] if c["symbol"] == "SOLUSDT")
    # 4h interval funding normalized to 8h: 0.0001 * (8/4) * 100 = 0.02%
    assert sol["funding_8h_pct"] == 0.02
    # Deduplicated identical news headlines across the remaining 5 mock feeds -> 1 item
    assert len(res["news"]["items"]) == 1
    assert res["macro"]["altcoin_season"]["sample_size_30d"] >= 1
    assert svc.snapshot_path.is_file()

    # Offline mode with zero network fetchers must succeed using saved snapshot / local cache
    offline_svc = MarketOverviewService(
        market_data_dir=market_dir,
        scanner_data_dir=scanner_dir,
        json_fetcher=lambda *a, **k: (_ for _ in ()).throw(AssertionError("no network allowed")),
        text_fetcher=lambda *a, **k: (_ for _ in ()).throw(AssertionError("no network allowed")),
    )
    offline = offline_svc.get_overview(live=False)
    assert offline["stale"] is True
    assert len(offline["core_coins"]) == 5

    # Clean directory without snapshot must also work offline
    fresh_offline = MarketOverviewService(
        market_data_dir=tmp_path / "empty_market",
        scanner_data_dir=scanner_dir,
        json_fetcher=lambda *a, **k: (_ for _ in ()).throw(AssertionError("no network allowed")),
        text_fetcher=lambda *a, **k: (_ for _ in ()).throw(AssertionError("no network allowed")),
    )
    cold = fresh_offline.get_overview(live=False)
    assert cold["source_mode"] == "offline"
    assert len(cold["core_coins"]) == 5
