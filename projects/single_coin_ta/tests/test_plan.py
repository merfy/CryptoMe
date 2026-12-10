"""仓位层（docs/03 第 4.4 节，验收用例 8）。"""

import unittest

from projects.single_coin_ta.config import settings
from projects.single_coin_ta.services import plan_service


class PlanTest(unittest.TestCase):
    """验收用例 8：止损距离缩短一半 ⇒ 理论仓位翻倍，但被 10% 权益上限夹住。"""

    def test_acceptance_8_halving_the_stop_doubles_the_notional(self):
        wide = plan_service.plan_position("AAAUSDT", 100.0, 90.0)   # 止损距离 10%
        tight = plan_service.plan_position("AAAUSDT", 100.0, 95.0)  # 止损距离 5%

        self.assertAlmostEqual(wide.notional_usd, 5_000.0)
        self.assertAlmostEqual(tight.notional_usd, 10_000.0)
        self.assertAlmostEqual(
            tight.notional_usd, wide.notional_usd * 2.0, places=6
        )
        self.assertEqual(wide.binding, plan_service.BINDING_RISK)

    def test_notional_never_exceeds_the_position_cap(self):
        tiny = plan_service.plan_position("AAAUSDT", 100.0, 99.0)  # 止损距离 1%
        cap = settings.PLAN_EQUITY_USD * settings.PLAN_MAX_POSITION_PCT / 100.0

        self.assertAlmostEqual(tiny.notional_usd, cap)
        self.assertLessEqual(tiny.notional_usd, cap)
        self.assertEqual(tiny.binding, plan_service.BINDING_POSITION_CAP)

    def test_risk_usd_matches_the_budget_when_uncapped(self):
        plan = plan_service.plan_position("AAAUSDT", 100.0, 95.0)
        budget = settings.PLAN_EQUITY_USD * settings.PLAN_RISK_PER_TRADE_PCT / 100.0

        self.assertAlmostEqual(plan.risk_usd, budget)

    def test_full_book_refuses_new_positions(self):
        plan = plan_service.plan_position(
            "AAAUSDT", 100.0, 95.0, open_positions=settings.PLAN_MAX_POSITIONS
        )

        self.assertEqual(plan.binding, plan_service.BINDING_FULL)
        self.assertEqual(plan.notional_usd, 0.0)
        self.assertEqual(plan_service.position_notional(100.0, 95.0, liquidity_cap_usd=None), 10_000.0)

    def test_invalid_stops_give_none(self):
        # 本模块不做空：止损不低于入场价就没有仓位可言。
        self.assertIsNone(plan_service.plan_position("AAAUSDT", 100.0, 100.0))
        self.assertIsNone(plan_service.plan_position("AAAUSDT", 100.0, 101.0))
        self.assertIsNone(plan_service.plan_position("AAAUSDT", None, 95.0))

    def test_liquidity_cap_binds_last(self):
        plan = plan_service.plan_position(
            "AAAUSDT", 100.0, 95.0, liquidity_cap_usd=2_000.0
        )

        self.assertEqual(plan.binding, plan_service.BINDING_LIQUIDITY)
        self.assertAlmostEqual(plan.notional_usd, 2_000.0)


if __name__ == "__main__":
    unittest.main()
