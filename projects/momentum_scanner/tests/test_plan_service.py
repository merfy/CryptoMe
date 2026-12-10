"""入场计划与仓位的离线测试：全是纯函数，不碰网络也不读文件。"""

import unittest

from projects.momentum_scanner.services import plan_service as plan


class LadderTest(unittest.TestCase):
    def test_three_equal_tranches(self):
        levels = plan.ladder_prices(100.0)

        self.assertEqual([label for label, _ in levels], ["市价", "挂 -3%", "挂 -5%"])
        self.assertAlmostEqual(levels[0][1], 100.0)
        self.assertAlmostEqual(levels[1][1], 97.0)
        self.assertAlmostEqual(levels[2][1], 95.0)


class SizingTest(unittest.TestCase):
    """仓位 = 单笔风险金额 ÷ 止损距离，再被三道夹子夹住。"""

    def test_risk_budget_drives_the_size(self):
        result = plan.plan_entry("AAAUSDT", 100.0)

        # 均价 (100+97+95)/3 = 97.3333；风险 100000×0.5% = 500；500 / 8% = 6250
        self.assertAlmostEqual(result.average_entry, 97.3333333, places=4)
        self.assertAlmostEqual(result.notional_usd, 6250.0, places=2)
        self.assertAlmostEqual(result.risk_usd, 500.0, places=2)
        self.assertEqual(result.binding, plan.BINDING_RISK)

    def test_stop_is_measured_from_the_average_entry(self):
        result = plan.plan_entry("AAAUSDT", 100.0)

        self.assertAlmostEqual(
            result.stop_price, result.average_entry * (1 - 0.08), places=6
        )

    def test_position_cap_binds_and_is_explained(self):
        result = plan.plan_entry("AAAUSDT", 100.0, max_position_pct=1.0)

        self.assertEqual(result.binding, plan.BINDING_POSITION_CAP)
        self.assertAlmostEqual(result.notional_usd, 1000.0)
        self.assertTrue(any("单币上限" in note for note in result.notes))

    def test_liquidity_cap_binds(self):
        result = plan.plan_entry("AAAUSDT", 100.0, liquidity_cap_usd=500.0)

        self.assertEqual(result.binding, plan.BINDING_LIQUIDITY)
        self.assertAlmostEqual(result.notional_usd, 500.0)

    def test_tranches_split_notional_equally_and_match_quantity(self):
        result = plan.plan_entry("AAAUSDT", 100.0)

        self.assertAlmostEqual(
            sum(t.notional_usd for t in result.tranches), result.notional_usd, places=6
        )
        for tranche in result.tranches:
            self.assertAlmostEqual(
                tranche.quantity, tranche.notional_usd / tranche.price, places=9
            )

    def test_full_book_blocks_new_entries(self):
        result = plan.plan_entry("AAAUSDT", 100.0, open_positions=3, max_positions=3)

        self.assertEqual(result.binding, plan.BINDING_FULL)
        self.assertEqual(result.notional_usd, 0.0)
        self.assertEqual(len(result.tranches), 3)
        self.assertTrue(any("别再开" in note or "先别开" in note for note in result.notes))

    def test_invalid_input_returns_none(self):
        for bad in (None, 0.0, -1.0):
            self.assertIsNone(plan.plan_entry("AAAUSDT", bad))
        self.assertIsNone(plan.plan_entry("AAAUSDT", 100.0, equity_usd=0.0))
        self.assertIsNone(plan.plan_entry("AAAUSDT", 100.0, stop_pct=0.0))


if __name__ == "__main__":
    unittest.main()
