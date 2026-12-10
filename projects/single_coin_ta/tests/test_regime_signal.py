"""状态层 + 入场层（docs/03 第 4.1 / 4.2 / 4.5 节，验收用例 1~5）。"""

import unittest

from projects.single_coin_ta.config import settings
from projects.single_coin_ta.services import regime_service, replay_service, signal_service
from projects.single_coin_ta.tests import helpers


class RegimeTest(unittest.TestCase):
    def test_acceptance_1_uptrend_is_tradable(self):
        regime = regime_service.classify_regime(helpers.ramp(230, start=100.0, step=1.0))

        self.assertEqual(regime.state, settings.STATE_UP)
        self.assertTrue(regime.tradable)

    def test_acceptance_2_downtrend_is_not_tradable(self):
        regime = regime_service.classify_regime(helpers.ramp(230, start=400.0, step=-1.0))

        self.assertEqual(regime.state, settings.STATE_DOWN)
        self.assertFalse(regime.tradable)

    def test_acceptance_3_short_history_is_unknown(self):
        regime = regime_service.classify_regime(helpers.ramp(100))

        self.assertEqual(regime.state, settings.STATE_UNKNOWN)
        self.assertFalse(regime.tradable)
        self.assertIsNone(regime.ma_long)

    def test_empty_series_does_not_raise(self):
        regime = regime_service.classify_regime([])

        self.assertEqual(regime.state, settings.STATE_UNKNOWN)
        self.assertEqual(regime.as_of_ms, 0)

    def test_acceptance_stage_one_price_above_a_falling_average(self):
        # 210~230 根之前有一段高位区，把长均线拽下来；近期价格上台阶，收盘回到均线之上。
        closes = [100.0] * 20 + [1000.0] * 20 + [100.0] * 190 + [110.0] * 20
        regime = regime_service.classify_regime(helpers.from_closes(closes))

        self.assertEqual(regime.state, settings.STATE_BASE)
        self.assertGreater(regime.close, regime.ma_long)
        self.assertLess(regime.slope_pct, 0.0)
        self.assertFalse(regime.tradable)

    def test_relative_strength_is_recorded_not_enforced(self):
        own = helpers.ramp(120, start=100.0, step=1.0)
        btc = helpers.ramp(120, start=100.0, step=0.1)
        regime = regime_service.classify_regime(own, btc_daily=btc)

        self.assertIsNotNone(regime.rs_vs_btc_pp)
        self.assertGreater(regime.rs_vs_btc_pp, 0.0)
        self.assertTrue(any("不拦截" in reason for reason in regime.reasons))

    def test_data_gap_ratio(self):
        contiguous = helpers.ramp(10)
        gapped = contiguous[:5] + contiguous[7:]

        self.assertEqual(regime_service.data_gap_ratio(contiguous), 0.0)
        self.assertGreater(regime_service.data_gap_ratio(gapped), 0.0)


class SignalTest(unittest.TestCase):
    """验收用例 5：收盘刚超过通道 ⇒ 触发；参考入场价 = close[t]。"""

    def test_acceptance_5_breakout_triggers_with_close_as_reference(self):
        daily = helpers.ramp(240, start=100.0, step=1.0, spread=0.5)
        signal = signal_service.evaluate("AAAUSDT", daily)

        self.assertTrue(signal.triggered)
        self.assertEqual(signal.veto_codes, ())
        self.assertAlmostEqual(signal.entry_price, daily[-1].close)
        self.assertAlmostEqual(
            signal.donchian_upper, max(candle.high for candle in daily[-21:-1])
        )
        self.assertLess(signal.stop_price, signal.entry_price)

    def test_replay_fills_at_the_next_bar_open(self):
        daily = helpers.ramp(240, start=100.0, step=1.0, spread=0.5)
        result = replay_service.replay("AAAUSDT", daily)

        self.assertTrue(result.trades)
        first = result.trades[0]
        # 状态层要 230 根预热，所以第一个可交易的决策 bar 是 index 229，
        # 成交落在它的下一根（index 230）开盘。
        signal_index = settings.REGIME_MIN_HISTORY_BARS - 1
        self.assertEqual(first.entry_ms, daily[signal_index + 1].open_time_ms)
        self.assertAlmostEqual(first.entry_price, daily[signal_index + 1].open)

    def test_not_triggered_when_close_is_below_the_channel(self):
        # 横盘后略微收低：状态仍是上升，但没有突破。
        daily = helpers.ramp(240, start=100.0, step=1.0, spread=3.0)
        signal = signal_service.evaluate("AAAUSDT", daily)

        self.assertFalse(signal.triggered)
        self.assertIn("未超过通道上沿", " ".join(signal.notes))

    def test_history_shortage_vetoes(self):
        signal = signal_service.evaluate("AAAUSDT", helpers.ramp(100))

        self.assertIn(settings.VETO_INSUFFICIENT_HISTORY, signal.veto_codes)
        self.assertIn(settings.VETO_REGIME_NOT_UP, signal.veto_codes)
        self.assertFalse(signal.triggered)

    def test_illiquid_veto_needs_the_external_input(self):
        daily = helpers.ramp(240, start=100.0, step=1.0)

        self.assertNotIn(
            settings.VETO_ILLIQUID,
            signal_service.evaluate("AAAUSDT", daily).veto_codes,
        )
        self.assertIn(
            settings.VETO_ILLIQUID,
            signal_service.evaluate(
                "AAAUSDT", daily, quote_volume_24h=1_000_000.0
            ).veto_codes,
        )

    def test_stablecoin_and_leveraged_pair_are_not_eligible(self):
        for symbol in ("USDCUSDT", "ETHUPUSDT", "BTCBULLUSDT"):
            with self.subTest(symbol=symbol):
                signal = signal_service.evaluate(symbol, helpers.ramp(240))
                self.assertIn(settings.VETO_NOT_ELIGIBLE, signal.veto_codes)


if __name__ == "__main__":
    unittest.main()
