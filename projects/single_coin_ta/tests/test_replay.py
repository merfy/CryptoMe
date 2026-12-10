"""回放引擎与验证层（docs/03 第 4.3 / 6 节，验收用例 6、7、9、10）。"""

import random
import unittest

from projects.single_coin_ta.config import settings
from projects.single_coin_ta.services import replay_service, validation_service
from projects.single_coin_ta.tests import helpers


def series_for(closes, *, atr_value=1.0, highs=None):
    """手工拼一份 `_Series`：ATR 固定，方便把出场算成手算得出的数。"""
    count = len(closes)
    return replay_service._Series(
        closes=list(closes),
        highs=list(highs) if highs else [close + 0.5 for close in closes],
        lows=[close - 0.5 for close in closes],
        ma=[None] * count,
        slope=[None] * count,
        atr=[atr_value] * count,
        upper=[None] * count,
    )


class SimulateTest(unittest.TestCase):
    """验收用例 6：追踪止损只上移，出场点是 close < trail 之后那一根的开盘。"""

    def setUp(self):
        self.closes = (
            [100.0]
            + [100.0 + 2.0 * (index - 1) for index in range(1, 21)]  # 100 → 138
            + [120.0, 110.0, 105.0, 104.0]
        )
        # open 一律等于 close，成交价与出场价就能直接对着收盘价读。
        self.daily = helpers.from_closes(self.closes, spread=1.0, opens=self.closes)
        self.cfg = settings.resolve_params()

    def test_trail_ratchets_and_exits_at_the_next_open(self):
        series = series_for(self.closes)
        trades = replay_service._simulate("AAAUSDT", self.daily, series, [0], self.cfg)

        self.assertEqual(len(trades), 1)
        trade = trades[0]
        self.assertEqual(trade.exit_reason, settings.EXIT_TRAIL_STOP)
        # 入场在第 1 根开盘 = 100，初始止损 100 - 2×1 = 98。
        self.assertAlmostEqual(trade.entry_price, 100.0)
        # 止损先被抬到 138 - 3×1 = 135，第 21 根收 120 < 135 ⇒ 第 22 根开盘出场。
        self.assertEqual(trade.exit_ms, self.daily[22].open_time_ms)
        self.assertAlmostEqual(trade.exit_price, 110.0)
        self.assertAlmostEqual(trade.mae_r, (100.0 - 99.5) / 2.0)
        self.assertAlmostEqual(trade.mfe_r, (138.5 - 100.0) / 2.0)

    def test_acceptance_7_a_new_high_does_not_save_the_bar(self):
        highs = [close + 0.5 for close in self.closes]
        highs[21] = 200.0  # 出场那根同时创出区间新高
        series = series_for(self.closes, highs=highs)
        trades = replay_service._simulate("AAAUSDT", self.daily, series, [0], self.cfg)

        trade = trades[0]
        # 出场只由 close < trail 触发，所以新高改不了出场事实与原因。
        self.assertEqual(trade.exit_reason, settings.EXIT_TRAIL_STOP)
        self.assertEqual(trade.exit_ms, self.daily[22].open_time_ms)
        self.assertAlmostEqual(trade.mfe_r, (200.0 - 100.0) / 2.0)

    def test_single_position_ignores_signals_while_in_a_trade(self):
        series = series_for(self.closes)
        trades = replay_service._simulate(
            "AAAUSDT", self.daily, series, [0, 1, 2], self.cfg
        )

        self.assertEqual(len(trades), 1)


class CostTest(unittest.TestCase):
    """验收用例 9：毛 +1.0R 的净收益 = 1.0R 减去往返成本折算的 R。"""

    def test_acceptance_9_net_r_subtracts_the_round_trip_cost(self):
        risk_per_unit = 2.0
        expected_cost_r = settings.ROUND_TRIP_COST_PCT / 100.0 * 100.0 / risk_per_unit

        self.assertAlmostEqual(replay_service.cost_in_r(100.0, risk_per_unit), expected_cost_r)
        self.assertAlmostEqual(
            replay_service.net_r(1.0, 100.0, risk_per_unit), 1.0 - expected_cost_r
        )
        self.assertAlmostEqual(expected_cost_r, 0.15)

    def test_zero_risk_does_not_blow_up(self):
        self.assertEqual(replay_service.cost_in_r(100.0, 0.0), 0.0)


class PurityTest(unittest.TestCase):
    """验收用例 10：同一份 K 线跑两次，结果完全一致。"""

    def test_acceptance_10_two_runs_are_identical(self):
        daily = helpers.ramp(300, start=100.0, step=1.0, spread=0.5)

        first = replay_service.replay("AAAUSDT", daily)
        second = replay_service.replay("AAAUSDT", daily)

        self.assertEqual(first.trades, second.trades)
        self.assertEqual(first.stats, second.stats)

    def test_random_mode_is_seeded_and_reproducible(self):
        daily = helpers.ramp(300, start=100.0, step=1.0, spread=0.5)

        first = replay_service.replay(
            "AAAUSDT", daily, entry_mode=replay_service.ENTRY_MODE_RANDOM,
            rng=random.Random(7), rule_trade_count=10,
        )
        second = replay_service.replay(
            "AAAUSDT", daily, entry_mode=replay_service.ENTRY_MODE_RANDOM,
            rng=random.Random(7), rule_trade_count=10,
        )

        self.assertEqual(first.trades, second.trades)


class StatsTest(unittest.TestCase):
    def test_empty_book_is_all_zeros(self):
        stats = replay_service.summarize([])

        self.assertEqual(stats.trades, 0)
        self.assertEqual(stats.profit_factor, 0.0)
        self.assertEqual(stats.max_drawdown_pct, 0.0)

    def test_uptrend_ramp_has_no_losing_trades(self):
        daily = helpers.ramp(300, start=100.0, step=1.0, spread=0.5)
        result = replay_service.replay("AAAUSDT", daily)

        self.assertGreater(result.stats.trades, 0)
        self.assertTrue(all(trade.r_multiple > 0 for trade in result.trades))
        self.assertEqual(result.stats.profit_factor, float("inf"))


class ValidationTest(unittest.TestCase):
    def setUp(self):
        self.panel = {
            "AAAUSDT": helpers.ramp(300, start=100.0, step=1.0, spread=0.5),
            "BBBUSDT": helpers.ramp(300, start=50.0, step=0.5, spread=0.25),
        }

    def test_cut_points_are_ascending_and_cover_the_panel(self):
        cuts = validation_service.cut_points(self.panel, 5)

        self.assertEqual(len(cuts), 7)
        self.assertEqual(cuts, sorted(cuts))
        self.assertEqual(cuts[0], min(daily[0].open_time_ms for daily in self.panel.values()))
        self.assertEqual(
            cuts[-1], max(daily[-1].open_time_ms + settings.DAY_MS for daily in self.panel.values())
        )

    def test_portfolio_replay_filters_trades_into_the_window(self):
        series = self.panel["AAAUSDT"]
        end_ms = series[280].open_time_ms + settings.DAY_MS
        early_low = series[100].open_time_ms
        late_low = series[250].open_time_ms

        wide = validation_service.replay_portfolio(
            self.panel, start_ms=early_low, end_ms=end_ms
        )
        narrow = validation_service.replay_portfolio(
            self.panel, start_ms=late_low, end_ms=end_ms
        )

        self.assertTrue(wide.trades)
        for trade in wide.trades:
            self.assertGreaterEqual(trade.entry_ms, early_low)
            self.assertLess(trade.entry_ms, end_ms)
        # 单调上升序列只会在预热结束后开一笔、然后一直持有到窗口末尾，
        # 所以把起点挪到那笔之后，窗口里就必须一笔都不剩。
        self.assertFalse(narrow.trades)

    def test_same_cell_counts_identical_param_dicts(self):
        fold = validation_service.FoldResult(
            fold=1, train_window=(0, 1), test_window=(1, 2), chosen=dict(settings.DEFAULT_PARAMS),
            train_trades=1, train_expectancy=0.1, test_trades=1, test_expectancy=0.1,
            test_profit_factor=1.5, test_return_pct=1.0,
        )
        other = validation_service.FoldResult(
            fold=2, train_window=(1, 2), test_window=(2, 3),
            chosen={**settings.DEFAULT_PARAMS, "EXIT_STOP_ATR_MULT": 3.0},
            train_trades=1, train_expectancy=0.1, test_trades=1, test_expectancy=0.1,
            test_profit_factor=1.5, test_return_pct=1.0,
        )

        count, dominant = validation_service._same_cell([fold, fold, other])

        self.assertEqual(count, 2)
        self.assertEqual(dominant, dict(settings.DEFAULT_PARAMS))


if __name__ == "__main__":
    unittest.main()
