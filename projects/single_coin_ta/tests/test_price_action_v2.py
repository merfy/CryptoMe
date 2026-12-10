from __future__ import annotations

import unittest
from dataclasses import replace
from datetime import datetime, timezone
from unittest import mock

from projects.single_coin_ta.clients.binance import Candle
from projects.single_coin_ta.services import price_action_service as pa
from projects.single_coin_ta.services import price_action_v2_service as v2
from projects.single_coin_ta.services import price_action_v2_validation as v2v
from projects.single_coin_ta.services import price_action_validation as pav
from projects.single_coin_ta.tests import helpers


def pivot(
    daily: list[Candle],
    index: int,
    kind: str = pa.SUPPORT,
    price: float = 100.0,
    confirm_index: int | None = None,
) -> pa.PivotEvent:
    return pa.PivotEvent(
        confirm_index=confirm_index if confirm_index is not None else index + 3,
        pivot_date=pa._day(daily[index]),
        price=price,
        kind=kind,
        timeframe="daily",
    )


def flat_daily(
    count: int = 30,
    *,
    high: float = 100.2,
    low: float = 99.8,
) -> list[Candle]:
    return [
        helpers.candle(index, 100.0, high, low, 100.0)
        for index in range(count)
    ]


class DistinctDefenseTest(unittest.TestCase):
    def test_adjacent_swing_points_count_as_one_defense(self) -> None:
        daily = flat_daily()
        events = [pivot(daily, 1), pivot(daily, 2)]

        count = v2.distinct_defenses(
            daily,
            29,
            events,
            level_price=100.0,
            atr=2.0,
            kind=pa.SUPPORT,
            params=v2.Params(),
        )

        self.assertEqual(count, 1)

    def test_less_than_seven_days_does_not_add_a_defense(self) -> None:
        daily = flat_daily(high=105.0, low=95.0)
        events = [pivot(daily, 1), pivot(daily, 6)]

        count = v2.distinct_defenses(
            daily,
            29,
            events,
            level_price=100.0,
            atr=2.0,
            kind=pa.SUPPORT,
            params=v2.Params(),
        )

        self.assertEqual(count, 1)

    def test_price_must_leave_the_level_by_one_atr(self) -> None:
        daily = flat_daily(high=101.5, low=98.5)
        events = [pivot(daily, 1), pivot(daily, 10)]

        count = v2.distinct_defenses(
            daily,
            29,
            events,
            level_price=100.0,
            atr=2.0,
            kind=pa.SUPPORT,
            params=v2.Params(),
        )

        self.assertEqual(count, 1)

    def test_two_independent_defenses_form_a_tradable_level(self) -> None:
        daily = flat_daily(25)
        for index in range(3, 7):
            daily[index] = helpers.candle(
                index, 108.0, 109.0, 107.0, 108.0
            )
        daily[19] = helpers.candle(19, 100.0, 100.2, 98.5, 99.0)
        daily[20] = helpers.candle(20, 99.0, 101.0, 99.0, 100.5)
        pivots = [
            pivot(daily, 1),
            pivot(daily, 12, confirm_index=15),
            pivot(daily, 4, pa.RESISTANCE, 110.0, confirm_index=7),
            pivot(daily, 14, pa.RESISTANCE, 110.0, confirm_index=17),
        ]

        levels = v2.active_levels(
            daily,
            20,
            atr=2.0,
            pivots=pivots,
            params=v2.Params(),
        )
        support = next(
            level for level in levels if abs(level.price - 100.0) < 1e-9
        )
        self.assertEqual(support.support_touches, 2)

        setup = pa.detect_setup(
            "TESTUSDT",
            daily,
            20,
            levels,
            atr=2.0,
            risk_multiplier=1.0,
            market_state="test",
            params=v2.Params(),
        )
        self.assertIsNotNone(setup)
        assert setup is not None
        self.assertEqual(setup.kind, pa.SETUP_RECOVERY)
        self.assertAlmostEqual(setup.stop_price, 100.0)

    def test_future_pivot_is_not_visible(self) -> None:
        daily = flat_daily(25)
        pivots = [
            pivot(daily, 1, confirm_index=4),
            pivot(daily, 15, confirm_index=18),
        ]

        levels = v2.active_levels(
            daily,
            10,
            atr=2.0,
            pivots=pivots,
            params=v2.Params(),
        )

        self.assertEqual(levels, [])


class RandomEntryTest(unittest.TestCase):
    def test_random_entry_keeps_count_and_price_geometry(self) -> None:
        daily = flat_daily(20)
        setup = pa.Setup(
            symbol="TESTUSDT",
            signal_index=2,
            signal_ms=daily[2].open_time_ms,
            kind=pa.SETUP_RECOVERY,
            level_price=95.0,
            stop_price=95.0,
            stop_distance_pct=5.0,
            target_price=110.0,
            reward_risk=2.0,
            touches=2,
            risk_multiplier=1.0,
            risk_budget_pct=0.25,
            risk_pct=0.25,
            position_pct=5.0,
            market_state="test",
            notes=(),
        )
        trade = pa.Trade(
            symbol="TESTUSDT",
            setup=setup.kind,
            signal_ms=setup.signal_ms,
            entry_ms=daily[3].open_time_ms,
            entry_price=100.0,
            exit_ms=daily[10].open_time_ms,
            exit_price=100.0,
            stop_price=95.0,
            target_price=110.0,
            risk_pct=0.25,
            gross_return_pct=0.0,
            net_return_pct=-0.3,
            r_multiple=-0.06,
            equity_return_pct=-0.015,
            exit_reason=pa.EXIT_END,
            holding_days=1,
        )
        candidate = pa.TradeCandidate(setup=setup, trade=trade)
        captured: list[pa.Setup] = []

        def fake_trade(symbol, candles, random_setup, params):
            captured.append(random_setup)
            entry = candles[random_setup.signal_index + 1]
            return replace(
                trade,
                signal_ms=random_setup.signal_ms,
                entry_ms=entry.open_time_ms,
                entry_price=entry.open,
                stop_price=random_setup.stop_price,
                target_price=random_setup.target_price,
            )

        cuts = [
            daily[0].open_time_ms,
            daily[10].open_time_ms,
            daily[-1].open_time_ms + 86_400_000,
        ]
        with mock.patch.object(
            v2v.pa, "candidate_trades", return_value=[candidate]
        ), mock.patch.object(
            v2v.pa, "_trade_from_setup", side_effect=fake_trade
        ):
            result = v2v.random_entry_control(
                {"TESTUSDT": daily},
                [],
                cuts=cuts,
                iterations=3,
                rule_trades=[trade],
                pivots_by_symbol={"TESTUSDT": []},
            )

        self.assertEqual(result.rule_trades, 1)
        self.assertEqual(result.mean_control_trades, 1.0)
        self.assertEqual(len(captured), 3)
        for random_setup in captured:
            entry = daily[random_setup.signal_index + 1].open
            self.assertAlmostEqual(
                (entry - random_setup.stop_price) / entry, 0.05
            )
            self.assertAlmostEqual(
                (random_setup.target_price - entry) / entry, 0.10
            )
            self.assertEqual(random_setup.risk_budget_pct, 0.25)


class GateTest(unittest.TestCase):
    def test_every_gate_must_pass(self) -> None:
        combined = pa.Summary(
            trades=120,
            wins=60,
            win_rate=50.0,
            expectancy_r=0.25,
            profit_factor=1.40,
            total_r=30.0,
            max_drawdown_r=5.0,
            avg_holding_days=10.0,
            net_return_pct=15.0,
            by_year=(),
        )
        cuts = [
            int(datetime(2021 + index, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
            for index in range(6)
        ]
        folds = tuple(
            pav.FoldResult(
                fold=index + 1,
                start_ms=cuts[index],
                end_ms=cuts[index + 1],
                trades=24,
                expectancy_r=0.25,
                profit_factor=1.4,
                total_r=6.0,
            )
            for index in range(5)
        )
        level_pass = pav.PlaceboResult(500, 0.25, 120, 0.0, 0.1, 120, 0.01)
        entry_pass = pav.PlaceboResult(500, 0.25, 120, 0.1, 0.1, 120, 0.01)
        entry_fail = pav.PlaceboResult(500, 0.25, 120, 0.20, 0.1, 120, 0.20)

        failed = v2v._gates(
            combined,
            folds,
            level_pass,
            entry_fail,
            best_year_removed=0.10,
            max_symbol_share=0.30,
        )
        passed = v2v._gates(
            combined,
            folds,
            level_pass,
            entry_pass,
            best_year_removed=0.10,
            max_symbol_share=0.30,
        )

        self.assertFalse(all(gate.passed for gate in failed))
        self.assertTrue(all(gate.passed for gate in passed))


if __name__ == "__main__":
    unittest.main()
