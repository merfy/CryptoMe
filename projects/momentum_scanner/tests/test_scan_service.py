import json
import unittest

from projects.momentum_scanner.clients.binance import Ticker
from projects.momentum_scanner.clients.coingecko import MarketData, SymbolMapper
from projects.momentum_scanner.config import settings
from projects.momentum_scanner.services import scan_service as svc
from projects.momentum_scanner.services import veto_service as vs
from projects.momentum_scanner.services.scan_service import DATA_QUALITY_OK, DATA_QUALITY_UNMAPPED
from projects.momentum_scanner.services.veto_service import VetoHit
from projects.momentum_scanner.store import snapshot
from projects.momentum_scanner.tests.helpers import (
    HOUR_MS,
    NOW_MS,
    FakeBinance,
    FakeFutures,
    book,
    coins_list,
    flat_candles,
    leverage_snapshot,
    make_candidate,
    make_result,
    make_series,
)


def clock():
    """固定时钟：让「实时扫描」也落在构造数据的时间轴上。"""
    return lambda: NOW_MS


class FakeCoinGecko:
    def __init__(self, mapping_entries=(), markets=None, binance_bases=None):
        self._coins = coins_list(mapping_entries)
        self._markets = markets or {}
        self.markets_calls = []
        # CoinGecko 记录的「这个 coin 在 Binance 以哪个 baseAsset 交易」
        self._binance_bases = binance_bases or {}
        self.binance_base_calls = []

    def coins_list(self):
        return self._coins

    def binance_spot_bases(self, coin_ids):
        self.binance_base_calls.append(list(coin_ids))
        wanted = set(coin_ids)
        return {k: v for k, v in self._binance_bases.items() if k in wanted}

    def markets(self, ids):
        self.markets_calls.append(list(ids))
        return {i: self._markets[i] for i in ids if i in self._markets}


def market(coin_id, name, cap):
    return MarketData(
        coingecko_id=coin_id,
        name=name,
        symbol=coin_id,
        market_cap_usd=cap,
        total_volume_usd=None,
        price_usd=None,
    )


def ticker(symbol, price, change, volume):
    return Ticker(symbol=symbol, last_price=price, change_pct_24h=change, quote_volume_24h=volume)


def build_binance(coins, btc_candles=None):
    fake = FakeBinance(
        candles_by_symbol={sym: series for sym, series, _ in coins},
        ticker_rows={sym: ticker(sym, series[-1].close, chg, 30_000_000.0)
                     for sym, series, chg in coins},
        symbol_list=[sym for sym, _, _ in coins],
    )
    if btc_candles is not None:
        fake.candles_by_symbol["BTCUSDT"] = btc_candles
    for sym, _, _ in coins:
        fake.depth_rows[sym] = book(1.0, 1.0005)
    return fake


class PrescreenTest(unittest.TestCase):
    def test_only_high_change_symbols_get_full_compute(self):
        hot = make_series()
        cold = flat_candles(1300, price=1.0)
        btc = flat_candles(1300)
        fake = FakeBinance(
            candles_by_symbol={"HOTUSDT": hot, "COLDUSDT": cold, "BTCUSDT": btc},
            ticker_rows={
                "HOTUSDT": ticker("HOTUSDT", 1.12, 12.0, 30_000_000.0),
                # 涨幅不到 10%，应该在粗筛就被丢掉，不产生 K 线请求
                "COLDUSDT": ticker("COLDUSDT", 1.0, 1.5, 30_000_000.0),
            },
            symbol_list=["HOTUSDT", "COLDUSDT"],
        )
        service = svc.ScanService(fake, None, cfg=settings.Settings(use_coingecko=False), now_provider=clock())
        result = service.run()

        self.assertEqual(result.scanned_symbols, 2)
        self.assertEqual(result.prescreened_skipped, 1)
        self.assertEqual(result.full_computed, 1)
        self.assertNotIn("COLDUSDT", fake.kline_calls)
        self.assertEqual(fake.kline_calls.count("HOTUSDT"), 1)


class NoDataTest(unittest.TestCase):
    """`no_data`：数据源没给数据，还是行情真的冷清（第 45 节）。"""

    def test_nothing_computed_with_errors_is_no_data(self):
        self.assertTrue(
            make_result([], full_computed=0, errors={"BTCUSDT": "HTTP 451"}).no_data
        )

    def test_nothing_computed_without_errors_is_just_a_quiet_market(self):
        self.assertFalse(make_result([], full_computed=0).no_data)

    def test_a_normal_scan_is_not_no_data(self):
        self.assertFalse(make_result([make_candidate()]).no_data)


class ScanDurationTest(unittest.TestCase):
    """扫描用时（第 43 节）：墙钟差，走注入的时钟，测试里也定得住。"""

    def test_result_records_how_long_the_scan_took(self):
        hot = make_series()
        btc = flat_candles(1300)
        fake = FakeBinance(
            candles_by_symbol={"HOTUSDT": hot, "BTCUSDT": btc},
            ticker_rows={"HOTUSDT": ticker("HOTUSDT", 1.12, 12.0, 30_000_000.0)},
            symbol_list=["HOTUSDT"],
        )
        # 时钟按调用次数走：run() 会在开场、粗筛、收尾各读一次。最后一次往前拨 4.5 秒，
        # 前面几次不动——这样不管中间多读几次，量出来的都是收尾那次减开场那次。
        ticks = {"n": 0}

        def tick() -> int:
            ticks["n"] += 1
            return NOW_MS + (4_500 if ticks["n"] > 1 else 0)

        service = svc.ScanService(
            fake, None, cfg=settings.Settings(use_coingecko=False), now_provider=tick
        )
        result = service.run()

        self.assertAlmostEqual(result.duration_seconds, 4.5)

    def test_a_clock_that_stands_still_gives_zero_not_a_negative(self):
        service = svc.ScanService(
            FakeBinance(candles_by_symbol={}, ticker_rows={}, symbol_list=[]),
            None,
            cfg=settings.Settings(use_coingecko=False),
            now_provider=clock(),
        )

        self.assertEqual(service.run().duration_seconds, 0.0)


class ClassificationTest(unittest.TestCase):
    def setUp(self):
        self.hot = make_series()
        self.btc = flat_candles(1300)
        self.binance = build_binance([("HOTUSDT", self.hot, 12.0)], self.btc)
        self.coingecko = FakeCoinGecko(
            [("hot", "hot", "Hot Token")], {"hot": market("hot", "Hot Token", 50_000_000.0)}
        )

    def _run(self):
        service = svc.ScanService(self.binance, self.coingecko, cfg=settings.Settings(rvol_basis="day"), now_provider=clock())
        return service.run()

    def test_full_marks_with_market_cap(self):
        result = self._run()
        candidate = result.candidates[0]
        self.assertEqual(candidate.score, 5)
        self.assertEqual(candidate.tier, settings.TIER_STRONG)
        self.assertEqual(candidate.data_quality, DATA_QUALITY_OK)
        self.assertEqual(candidate.name, "Hot Token")
        self.assertAlmostEqual(candidate.market_cap_usd, 50_000_000.0)

    def test_conditions_match_documented_order(self):
        candidate = self._run().candidates[0]
        self.assertEqual(
            [c.label for c in candidate.conditions],
            ["24h涨幅", "RVOL50", "流通市值", "24h成交额", "相对BTC强度"],
        )
        self.assertTrue(all(c.passed for c in candidate.conditions))

    def test_missing_mapping_costs_the_market_cap_condition(self):
        service = svc.ScanService(
            self.binance, None, cfg=settings.Settings(rvol_basis="day"), now_provider=clock()
        )
        candidate = service.run().candidates[0]
        self.assertEqual(candidate.data_quality, DATA_QUALITY_UNMAPPED)
        self.assertEqual(candidate.score, 4)
        self.assertEqual(candidate.tier, settings.TIER_WATCH)
        self.assertIn(settings.VETO_DATA_QUALITY, candidate.veto_codes)

    def test_low_volume_drops_to_watch_tier(self):
        # rvol = 350k/100k = 3.5（过），24h 成交额 = 8.4M（不过）
        series = make_series(recent_volume=350_000.0)
        fake = build_binance([("HOTUSDT", series, 12.0)], self.btc)
        service = svc.ScanService(
            fake,
            FakeCoinGecko([("hot", "hot", "Hot")], {"hot": market("hot", "Hot", 50_000_000.0)}),
            cfg=settings.Settings(rvol_basis="day"),
            now_provider=clock(),
        )
        candidate = service.run().candidates[0]
        self.assertEqual(candidate.score, 4)
        failed = [c.label for c in candidate.conditions if not c.passed]
        self.assertEqual(failed, ["24h成交额"])


class TokenizedPoolTest(unittest.TestCase):
    """代币化股票涨得再猛也不该进候选池（docs 01 第 19.4 节）。"""

    def setUp(self):
        self.btc = flat_candles(1300)
        self.coingecko = FakeCoinGecko(
            [
                ("hot", "hot", "Hot Token"),
                ("aaoib", "aaoib", "Applied Optoelectronics (bStocks Tokenized Stock)"),
            ],
            {"hot": market("hot", "Hot Token", 50_000_000.0)},
        )

    def _binance(self):
        return build_binance(
            [("AAOIBUSDT", make_series(), 12.0), ("HOTUSDT", make_series(), 12.0)], self.btc
        )

    def test_tokenized_stock_is_dropped_before_any_kline_work(self):
        fake = self._binance()
        service = svc.ScanService(
            fake, self.coingecko, cfg=settings.Settings(rvol_basis="day"), now_provider=clock()
        )
        result = service.run()

        self.assertEqual([c.symbol for c in result.candidates], ["HOTUSDT"])
        self.assertEqual(result.excluded_tokenized, ["AAOIBUSDT"])
        self.assertNotIn("AAOIBUSDT", fake.kline_calls)
        self.assertNotIn("aaoib", self.coingecko.markets_calls[0])

    def test_tokenized_stock_does_not_consume_a_full_compute_slot(self):
        # 它排在候选列表第一位：剔除如果发生在截断之后，占掉名额的就是它。
        service = svc.ScanService(
            self._binance(),
            self.coingecko,
            cfg=settings.Settings(rvol_basis="day", max_full_compute=1),
            now_provider=clock(),
        )

        self.assertEqual([c.symbol for c in service.run().candidates], ["HOTUSDT"])


class SortingTest(unittest.TestCase):
    def test_strong_before_watch_then_by_rvol(self):
        strong_high = make_series(recent_volume=900_000.0)
        strong_low = make_series(recent_volume=500_000.0)
        watch = make_series(recent_volume=100_000.0)
        btc = flat_candles(1300)
        fake = build_binance(
            [("AAAUSDT", strong_low, 12.0), ("BBBUSDT", watch, 12.0), ("CCCUSDT", strong_high, 12.0)],
            btc,
        )
        coingecko = FakeCoinGecko(
            [("aaa", "aaa", "A"), ("bbb", "bbb", "B"), ("ccc", "ccc", "C")],
            {
                "aaa": market("aaa", "A", 50_000_000.0),
                "bbb": market("bbb", "B", 50_000_000.0),
                "ccc": market("ccc", "C", 50_000_000.0),
            },
        )
        service = svc.ScanService(fake, coingecko, cfg=settings.Settings(rvol_basis="day"), now_provider=clock())
        symbols = [c.symbol for c in service.run().candidates]
        self.assertEqual(symbols, ["CCCUSDT", "AAAUSDT", "BBBUSDT"])


class VetoIntegrationTest(unittest.TestCase):
    def test_thin_book_triggers_liquidity_veto(self):
        hot = make_series()
        btc = flat_candles(1300)
        fake = build_binance([("HOTUSDT", hot, 12.0)], btc)
        fake.depth_rows["HOTUSDT"] = book(1.0, 1.05)
        service = svc.ScanService(fake, None, cfg=settings.Settings(use_coingecko=False), now_provider=clock())
        candidate = service.run().candidates[0]
        self.assertIn(settings.VETO_LIQUIDITY, candidate.veto_codes)

    def test_distribution_is_advisory_not_blocking(self):
        """派发结构降级后：命中它不算否决，也不让 passed_all_veto 变 False。"""
        candidate = make_candidate(
            veto=[
                VetoHit(settings.VETO_DISTRIBUTION, vs.STATUS_TRIGGERED, "命中 2 项"),
                VetoHit(settings.VETO_LIQUIDITY, vs.STATUS_PASSED, "价差与滑点均在阈值内"),
            ]
        )
        self.assertEqual(candidate.veto_codes, [settings.VETO_DISTRIBUTION])
        self.assertEqual(candidate.advisory_veto_codes, [settings.VETO_DISTRIBUTION])
        self.assertEqual(candidate.blocking_veto_codes, [])
        self.assertTrue(candidate.passed_all_veto)

    def test_hard_veto_still_blocks(self):
        candidate = make_candidate(
            veto=[
                VetoHit(settings.VETO_DISTRIBUTION, vs.STATUS_TRIGGERED, "命中 2 项"),
                VetoHit(settings.VETO_LIQUIDITY, vs.STATUS_TRIGGERED, "价差超阈值"),
            ]
        )
        self.assertEqual(candidate.blocking_veto_codes, [settings.VETO_LIQUIDITY])
        self.assertFalse(candidate.passed_all_veto)

    def test_unknown_rules_are_reported_separately(self):
        hot = make_series()
        fake = build_binance([("HOTUSDT", hot, 12.0)], flat_candles(1300))
        service = svc.ScanService(fake, None, cfg=settings.Settings(use_coingecko=False), now_provider=clock())
        candidate = service.run().candidates[0]
        # 没接解锁日历/合约/安全事件源，这些必须是 unknown 而不是 passed
        self.assertIn(settings.VETO_UNLOCK, candidate.unknown_veto_codes)
        self.assertIn(settings.VETO_LEVERAGE, candidate.unknown_veto_codes)
        self.assertNotIn(settings.VETO_UNLOCK, candidate.veto_codes)


class LeverageTest(unittest.TestCase):
    """VETO_LEVERAGE 接入合约数据。"""

    def service(self, futures):
        fake = build_binance([("HOTUSDT", make_series(), 12.0)], flat_candles(1300))
        return svc.ScanService(
            fake, None, futures=futures,
            cfg=settings.Settings(use_coingecko=False), now_provider=clock(),
        )

    def candidate(self, futures):
        return self.service(futures).run().candidates[0]

    def test_extreme_oi_and_funding_triggers(self):
        futures = FakeFutures(
            perps=["HOTUSDT"],
            snapshots={"HOTUSDT": leverage_snapshot(oi_change_pct=80.0, funding_8h_pct=0.20)},
        )
        candidate = self.candidate(futures)
        self.assertIn(settings.VETO_LEVERAGE, candidate.veto_codes)
        self.assertIn("80.0", next(
            h.detail for h in candidate.veto if h.code == settings.VETO_LEVERAGE
        ))

    def test_calm_market_passes(self):
        futures = FakeFutures(
            perps=["HOTUSDT"],
            snapshots={"HOTUSDT": leverage_snapshot(oi_change_pct=5.0, funding_8h_pct=0.01)},
        )
        candidate = self.candidate(futures)
        self.assertNotIn(settings.VETO_LEVERAGE, candidate.veto_codes)
        self.assertNotIn(settings.VETO_LEVERAGE, candidate.unknown_veto_codes)

    def test_oi_alone_is_not_enough(self):
        """规则是「OI 高 **且** 资金费率高」，缺一不可。"""
        futures = FakeFutures(
            perps=["HOTUSDT"],
            snapshots={"HOTUSDT": leverage_snapshot(oi_change_pct=200.0, funding_8h_pct=0.001)},
        )
        candidate = self.candidate(futures)
        self.assertNotIn(settings.VETO_LEVERAGE, candidate.veto_codes)

    def test_values_are_recorded_on_candidate(self):
        futures = FakeFutures(
            perps=["HOTUSDT"],
            snapshots={"HOTUSDT": leverage_snapshot(
                oi_change_pct=42.5, funding_8h_pct=0.037, oi_notional_usd=12_345_678.0
            )},
        )
        candidate = self.candidate(futures)
        self.assertAlmostEqual(candidate.oi_change_24h_pct, 42.5)
        self.assertAlmostEqual(candidate.funding_8h_pct, 0.037)
        self.assertAlmostEqual(candidate.oi_notional_usd, 12_345_678.0)

    def test_coin_without_perp_is_not_queried(self):
        """现货有、合约没有的币很常见（实测 502 个现货对里约 3 成没有合约），
        不该为它们发请求，也不该把 unknown 记成错误。"""
        futures = FakeFutures(perps=["OTHERUSDT"], snapshots={})
        candidate = self.candidate(futures)
        self.assertEqual(futures.calls, [])
        self.assertIn(settings.VETO_LEVERAGE, candidate.unknown_veto_codes)
        self.assertIsNone(candidate.oi_change_24h_pct)

    def test_fetch_failure_leaves_unknown_and_is_reported(self):
        class Broken:
            def perp_symbols(self):
                return {"HOTUSDT"}

            def leverage_snapshot(self, symbol, end_time_ms=None):
                raise RuntimeError("HTTP 451")

        service = self.service(Broken())
        result = service.run()
        self.assertIn(settings.VETO_LEVERAGE, result.candidates[0].unknown_veto_codes)
        self.assertIn("futures:HOTUSDT", result.errors)

    def test_without_futures_client_everything_stays_unknown(self):
        candidate = self.candidate(None)
        self.assertIn(settings.VETO_LEVERAGE, candidate.unknown_veto_codes)
        self.assertIsNone(candidate.funding_8h_pct)


class HistoricalModeTest(unittest.TestCase):
    def test_price_comes_from_candles_not_live_ticker(self):
        series = make_series()
        btc = flat_candles(1300)
        fake = build_binance([("HOTUSDT", series, 12.0)], btc)
        # 实时 ticker 报一个离谱的价格，历史模式下必须忽略它
        fake.ticker_rows["HOTUSDT"] = ticker("HOTUSDT", 999.0, 12.0, 30_000_000.0)
        end = series[-1].open_time_ms + HOUR_MS
        service = svc.ScanService(fake, None, cfg=settings.Settings(use_coingecko=False), now_provider=clock())
        candidate = service.run(symbols=["HOTUSDT"], end_time_ms=end).candidates[0]
        self.assertAlmostEqual(candidate.price, series[-1].close, places=9)

    def test_started_utc_recorded(self):
        fake = build_binance([("HOTUSDT", make_series(), 12.0)], flat_candles(1300))
        service = svc.ScanService(fake, None, cfg=settings.Settings(use_coingecko=False), now_provider=clock())
        result = service.run(symbols=["HOTUSDT"])
        self.assertTrue(result.scan_started_utc.endswith("+00:00"))

    def test_prescreen_uses_history_not_live_tickers(self):
        """历史回归的粗筛必须看历史涨幅：用今天的 ticker 会把今天的强势币选进来，
        再去算它们过去的表现，回测就成了后视镜。"""
        hot_back_then = make_series()
        calm_back_then = flat_candles(1300)
        end = hot_back_then[-1].open_time_ms + HOUR_MS
        fake = FakeBinance(
            candles_by_symbol={
                "AAAUSDT": hot_back_then,
                "BBBUSDT": calm_back_then,
                "BTCUSDT": flat_candles(1300),
            },
            ticker_rows={
                # 今天的涨跌恰好和历史相反
                "AAAUSDT": ticker("AAAUSDT", 1.0, -5.0, 30_000_000.0),
                "BBBUSDT": ticker("BBBUSDT", 1.0, 50.0, 30_000_000.0),
            },
            symbol_list=["AAAUSDT", "BBBUSDT"],
        )
        service = svc.ScanService(
            fake, None, cfg=settings.Settings(use_coingecko=False), now_provider=clock()
        )
        result = service.run(end_time_ms=end)

        self.assertEqual(result.scanned_symbols, 2)
        self.assertEqual(result.prescreened_skipped, 1)
        self.assertEqual([c.symbol for c in result.candidates], ["AAAUSDT"])
        # 粗筛每个币都会问一次 K 线；BBBUSDT 只在粗筛出现，不该进入精算
        self.assertEqual(fake.kline_calls.count("BBBUSDT"), 1)
        self.assertEqual(fake.kline_calls.count("AAAUSDT"), 2)


class SnapshotTest(unittest.TestCase):
    def test_result_is_json_serializable(self):
        hot = make_series()
        fake = build_binance([("HOTUSDT", hot, 12.0)], flat_candles(1300))
        coingecko = FakeCoinGecko(
            [("hot", "hot", "Hot")], {"hot": market("hot", "Hot", 50_000_000.0)}
        )
        service = svc.ScanService(fake, coingecko, cfg=settings.Settings(rvol_basis="day"), now_provider=clock())
        payload = snapshot.result_to_dict(service.run())

        text = json.dumps(payload, ensure_ascii=False)
        self.assertIn("HOTUSDT", text)
        self.assertEqual(payload["counts"]["strong"], 1)
        self.assertEqual(payload["candidates"][0]["score_text"], "5/5")
        self.assertIn("veto_codes", payload["candidates"][0])
        self.assertNotIn("Infinity", text)

class AmbiguousSymbolTest(unittest.TestCase):
    """撞名的 symbol 要靠「Binance 上以哪个 baseAsset 挂牌」自证身份。

    实测 Binance 现货 491 个 baseAsset 里有 172 个在 CoinGecko 撞名，如果撞名
    就一律放弃，会连带丢掉市值条件和骗到一票否决，所以这条路径必须有测试。
    """

    def candidate_of(self, gecko):
        fake = build_binance([("GTCUSDT", make_series(), 12.0)], flat_candles(1300))
        service = svc.ScanService(
            fake, gecko, cfg=settings.Settings(rvol_basis="day"), now_provider=clock()
        )
        return service.run(symbols=["GTCUSDT"]).candidates[0]

    def test_resolved_when_only_one_candidate_is_listed_on_binance(self):
        gecko = FakeCoinGecko(
            mapping_entries=[("gitcoin", "gtc", "Gitcoin"), ("other-gtc", "gtc", "Other")],
            markets={"gitcoin": market("gitcoin", "Gitcoin", 50_000_000)},
            binance_bases={"gitcoin": "GTC"},
        )
        candidate = self.candidate_of(gecko)

        self.assertEqual(candidate.coingecko_id, "gitcoin")
        self.assertEqual(candidate.data_quality, DATA_QUALITY_OK)
        self.assertEqual(candidate.market_cap_usd, 50_000_000)
        self.assertEqual(candidate.score_text, "5/5")

    def test_stays_unmapped_when_no_candidate_is_listed_on_binance(self):
        gecko = FakeCoinGecko(
            mapping_entries=[("gitcoin", "gtc", "Gitcoin"), ("other-gtc", "gtc", "Other")],
            markets={"gitcoin": market("gitcoin", "Gitcoin", 50_000_000)},
            binance_bases={},
        )
        candidate = self.candidate_of(gecko)

        self.assertIsNone(candidate.coingecko_id)
        self.assertEqual(candidate.data_quality, DATA_QUALITY_UNMAPPED)
        self.assertIsNone(candidate.market_cap_usd)
        self.assertEqual(candidate.score_text, "4/5")

    def test_unique_symbol_never_triggers_the_extra_lookup(self):
        gecko = FakeCoinGecko(
            mapping_entries=[("gitcoin", "gtc", "Gitcoin")],
            markets={"gitcoin": market("gitcoin", "Gitcoin", 50_000_000)},
        )
        candidate = self.candidate_of(gecko)

        self.assertEqual(candidate.coingecko_id, "gitcoin")
        self.assertEqual(gecko.binance_base_calls, [])



if __name__ == "__main__":
    unittest.main()
