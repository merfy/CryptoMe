"""指标层：SMA / 斜率 / Wilder ATR / 唐奇安通道（docs/03 第 4.1~4.3、5.3 节）。"""

import unittest

from projects.single_coin_ta.services import indicator_service as ind
from projects.single_coin_ta.tests import helpers


class SmaTest(unittest.TestCase):
    def test_window_mean_and_leading_none(self):
        values = [1.0, 2.0, 3.0, 4.0, 5.0]
        out = ind.sma_series(values, 3)

        self.assertEqual(out[:2], [None, None])
        self.assertAlmostEqual(out[2], 2.0)
        self.assertAlmostEqual(out[3], 3.0)
        self.assertAlmostEqual(out[4], 4.0)
        self.assertAlmostEqual(ind.sma(values, 3), 4.0)

    def test_non_positive_window_rejected(self):
        with self.assertRaises(ValueError):
            ind.sma_series([1.0], 0)


class SlopeTest(unittest.TestCase):
    def test_slope_is_percent_change_of_the_average(self):
        # 均线序列 100 → 110，回看 1 根，斜率 = +10%。
        self.assertAlmostEqual(ind.slope_pct([100.0, 110.0], 1), 10.0)

    def test_slope_needs_window_bars(self):
        self.assertIsNone(ind.slope_pct([100.0], 1))
        self.assertEqual(ind.slope_pct_series([100.0], 1), [None])


class AtrTest(unittest.TestCase):
    def test_wilder_smoothing_hand_checked(self):
        # 每根 high-low = 2、且没有跳空 → 每个 TR 都是 2 → ATR 恒为 2。
        daily = [
            helpers.candle(index, 100.0, 101.0, 99.0, 100.0) for index in range(5)
        ]
        out = ind.atr_series(daily, 2)

        self.assertIsNone(out[1])  # 种子要 window 个 TR
        self.assertAlmostEqual(out[2], 2.0)
        self.assertAlmostEqual(out[3], 2.0)
        self.assertAlmostEqual(ind.atr(daily, 2), 2.0)

    def test_gap_counts_into_true_range(self):
        daily = [
            helpers.candle(0, 100.0, 101.0, 99.0, 100.0),
            helpers.candle(1, 110.0, 111.0, 109.0, 110.0),  # 向上跳空 9
        ]
        # TR[1] = max(2, |111-100|, |109-100|) = 11；window=1 ⇒ ATR = 11。
        self.assertAlmostEqual(ind.atr(daily, 1), 11.0)

    def test_too_few_bars_gives_none(self):
        daily = [helpers.candle(index, 1.0, 1.0, 1.0, 1.0) for index in range(3)]

        self.assertEqual(ind.atr_series(daily, 20), [None, None, None])
        self.assertIsNone(ind.atr(daily, 20))


class DonchianTest(unittest.TestCase):
    """验收用例 4：通道上沿是前 20 根的最高价，**不含**当前这根。"""

    def test_excludes_current_bar(self):
        highs = [float(index) for index in range(30)]
        daily = [
            helpers.candle(index, value, value, value - 1.0, value)
            for index, value in enumerate(highs)
        ]

        # 最后一根 index=29 的通道上沿 = max(high[9..28]) = 28。
        self.assertEqual(ind.donchian_upper(daily, 20), 28.0)
        self.assertEqual(ind.donchian_upper_series(daily, 20)[-1], 28.0)

    def test_needs_window_plus_one_bars(self):
        daily = [helpers.candle(index, 1.0, 1.0, 1.0, 1.0) for index in range(20)]

        self.assertIsNone(ind.donchian_upper(daily, 20))

    def test_widest_window_wins(self):
        daily = helpers.ramp(30, start=100.0, step=1.0, spread=0.0)

        self.assertAlmostEqual(ind.donchian_upper(daily, 5), 128.0)
        self.assertAlmostEqual(ind.donchian_upper(daily, 25), 128.0)


class RollingMaxTest(unittest.TestCase):
    def test_matches_naive_window_max(self):
        values = [3.0, 1.0, 4.0, 1.0, 5.0, 9.0, 2.0, 6.0]
        out = ind._rolling_max(values, 3)
        naive = [None if index < 3 else max(values[index - 3 : index]) for index in range(len(values))]

        self.assertEqual(out, naive)


if __name__ == "__main__":
    unittest.main()
