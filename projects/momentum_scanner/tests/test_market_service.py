import unittest

from projects.momentum_scanner.clients.binance import Candle
from projects.momentum_scanner.services import market_service as ms
from projects.momentum_scanner.tests.helpers import HOUR_MS, NOW_MS, candle, flat_candles, make_series, ramp_candles


class ClosedCandlesTest(unittest.TestCase):
    def test_drops_last_when_now_unknown(self):
        self.assertEqual(len(ms.closed_candles(flat_candles(5))), 4)

    def test_keeps_all_when_now_given(self):
        self.assertEqual(len(ms.closed_candles(flat_candles(5), now_ms=NOW_MS)), 5)

    def test_filters_partially_complete_hour(self):
        candles = flat_candles(5)
        self.assertEqual(len(ms.closed_candles(candles, now_ms=NOW_MS - HOUR_MS // 2)), 4)

    def test_empty(self):
        self.assertEqual(ms.closed_candles([]), [])


class RollingChangeTest(unittest.TestCase):
    def test_basic(self):
        self.assertAlmostEqual(ms.rolling_change_pct([1.0] * 24 + [1.25]), 25.0)

    def test_insufficient_history(self):
        with self.assertRaises(ms.InsufficientHistory):
            ms.rolling_change_pct([1.0] * 10)

    def test_uses_exact_lookback(self):
        # 基准是 24 根之前那根的收盘价，中间那根极值不该影响结果。
        self.assertAlmostEqual(ms.rolling_change_pct([1.0] * 24 + [9.0, 2.0]), 100.0)


class RvolTest(unittest.TestCase):
    def test_day_basis(self):
        volumes = [100.0] * (1300 - 24) + [500.0] * 24
        self.assertAlmostEqual(ms.rvol50(volumes, basis="day"), 5.0, places=6)

    def test_day_basis_insufficient_history(self):
        with self.assertRaises(ms.InsufficientHistory):
            ms.rvol50([100.0] * 100, basis="day")

    def test_day_basis_ignores_current_day_in_baseline(self):
        # 把最近 24 小时拉爆，基线不该跟着变大，比值应同比放大。
        base = [100.0] * 1300
        hot = list(base[:-24]) + [1000.0] * 24
        self.assertAlmostEqual(
            ms.rvol50(hot, basis="day") / ms.rvol50(base, basis="day"), 10.0, places=6
        )

    def test_hour_basis(self):
        self.assertAlmostEqual(ms.rvol50([10.0] * 50 + [50.0], basis="hour"), 5.0)

    def test_unknown_basis(self):
        with self.assertRaises(ValueError):
            ms.rvol50([1.0] * 1300, basis="week")

    def test_zero_baseline_is_rejected(self):
        with self.assertRaises(ms.InsufficientHistory):
            ms.rvol50([0.0] * 1300, basis="day")


class VolumeTest(unittest.TestCase):
    def test_quote_volume_24h(self):
        self.assertAlmostEqual(ms.quote_volume_24h([1.0] * 24), 24.0)

    def test_relative_strength_is_percentage_points(self):
        self.assertAlmostEqual(ms.relative_strength_pp(12.5, -0.8), 13.3)


class OrderBookTest(unittest.TestCase):
    def test_spread(self):
        self.assertAlmostEqual(
            ms.bid_ask_spread_pct(100.0, 100.5), 0.5 / 100.25, places=9
        )

    def test_invalid_book(self):
        with self.assertRaises(ValueError):
            ms.bid_ask_spread_pct(0.0, 1.0)

    def test_slippage_negligible_on_deep_book(self):
        self.assertLess(
            ms.slippage_pct([[100.0, 1e6]], [[99.99, 1e6]], 10_000.0), 0.0001
        )

    def test_slippage_positive_on_thin_book(self):
        self.assertGreater(
            ms.slippage_pct([[100.0, 10.0], [102.0, 1e4]], [[99.9, 1e4]], 5_000.0), 0.005
        )

    def test_book_too_thin_returns_infinity(self):
        # 「吃不下计划仓位」= 第 3 条要否决的盘口太薄，用 inf 表达而不是报错。
        self.assertEqual(
            ms.slippage_pct([[100.0, 1e-4]], [[99.0, 1e-4]], 1_000_000.0), float("inf")
        )


class DistributionTest(unittest.TestCase):
    def test_clean_pump_has_no_signal(self):
        candles = make_series()
        self.assertEqual(ms.distribution_signals(ms.closed_candles(candles)), [])

    def test_upper_shadow_requires_new_high(self):
        prior = flat_candles(24, volume=1000.0)
        recent = []
        for i in range(24):
            price = 1.0 + i * 0.01
            recent.append(
                candle(
                    prior[-1].open_time_ms + (i + 1) * HOUR_MS,
                    price,
                    price * 1.5,
                    price * 0.999,
                    price * 1.001,
                    1000.0,
                )
            )
        hits = ms.distribution_signals(prior + recent)
        self.assertIn(ms.DIST_UPPER_SHADOW, hits)

    def test_volume_stall_needs_no_new_high_and_red(self):
        prior = flat_candles(24, volume=1000.0)
        recent = []
        price = 1.0
        for i in range(24):
            open_time = prior[-1].open_time_ms + (i + 1) * HOUR_MS
            if i in (10, 11):
                recent.append(
                    candle(open_time, price, price, price * 0.97, price * 0.98, 10_000.0)
                )
            else:
                recent.append(candle(open_time, price, price * 1.001, price, price, 1000.0))
        hits = ms.distribution_signals(prior + recent)
        self.assertIn(ms.DIST_VOLUME_STALL, hits)

    def test_sustained_pump_is_not_stall(self):
        # 每一小时都远超「当前行情自身的常规量」，但一路向上 —— 不该判成派发。
        prior = flat_candles(24, volume=1000.0)
        recent = ramp_candles(
            24, [50_000.0] * 24, 1.0, 2.0, end_open_ms=prior[-1].open_time_ms + HOUR_MS
        )
        self.assertNotIn(ms.DIST_VOLUME_STALL, ms.distribution_signals(prior + recent))

    def test_fake_breakout(self):
        prior = flat_candles(24, volume=1000.0)
        prior_high = max(c.high for c in prior)
        recent = flat_candles(
            24, volume=1000.0, end_open_ms=prior[-1].open_time_ms + HOUR_MS
        )
        # 中途冲上去，最后又跌回前高之下
        recent[5] = candle(recent[5].open_time_ms, 1.0, prior_high * 1.05, 1.0, 1.0, 1000.0)
        recent[-1] = candle(recent[-1].open_time_ms, 1.0, 1.001, 0.9, 0.9, 1000.0)
        self.assertIn(ms.DIST_FAKE_BREAKOUT, ms.distribution_signals(prior + recent))

    def test_not_enough_history(self):
        self.assertEqual(ms.distribution_signals(flat_candles(40)), [])


class BuildMetricsTest(unittest.TestCase):
    def test_synthetic_series(self):
        metrics = ms.build_metrics(
            make_series(), flat_candles(1300), rvol_basis="day", now_ms=NOW_MS
        )
        self.assertAlmostEqual(metrics.change_24h_pct, 12.0, places=4)
        self.assertAlmostEqual(metrics.rvol50, 5.0, places=4)
        self.assertAlmostEqual(metrics.quote_volume_24h_usd, 12_000_000.0)
        self.assertAlmostEqual(metrics.rel_strength_pp, 12.0, places=4)

    def test_missing_btc_degrades_gracefully(self):
        metrics = ms.build_metrics(make_series(), None, rvol_basis="day", now_ms=NOW_MS)
        self.assertIsNone(metrics.rel_strength_pp)
        self.assertIsNone(metrics.btc_change_24h_pct)

    def test_short_series_raises(self):
        with self.assertRaises(ms.InsufficientHistory):
            ms.build_metrics(flat_candles(10), None, rvol_basis="day", now_ms=NOW_MS)


if __name__ == "__main__":
    unittest.main()
