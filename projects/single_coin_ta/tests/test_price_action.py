from __future__ import annotations

import unittest
from datetime import date, datetime, timezone
from random import Random
from unittest import mock

from projects.single_coin_ta import price_action as cli
from projects.single_coin_ta.clients.binance import Candle
from projects.single_coin_ta.services import price_action_service as pa
from projects.single_coin_ta.services import price_action_validation as pav


DAY_MS = 86_400_000


def date_from_ms(ms: int) -> date:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).date()


def candle(day: int, o: float, h: float, l: float, c: float) -> Candle:
    return Candle(
        open_time_ms=int(datetime(2024, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
        + day * DAY_MS,
        open=o,
        high=h,
        low=l,
        close=c,
        volume=1.0,
        quote_volume=1_000_000.0,
    )


class PivotTest(unittest.TestCase):
    def test_pivot_is_not_visible_until_right_window_closes(self) -> None:
        candles = [
            candle(0, 9, 10, 9, 10),
            candle(1, 10, 11, 10, 11),
            candle(2, 11, 12, 11, 12),
            candle(3, 12, 15, 12, 13),
            candle(4, 13, 14, 12, 13),
            candle(5, 13, 13, 11, 12),
            candle(6, 12, 12, 10, 11),
        ]
        events = pa.prepare_pivots(candles, pa.Params(pivot_width=2))
        top = [event for event in events if event.kind == pa.RESISTANCE]
        self.assertTrue(top)
        self.assertEqual(max(event.price for event in top), 15)
        self.assertGreaterEqual(min(event.confirm_index for event in top), 4)

    def test_weekly_bars_drop_the_incomplete_current_week(self) -> None:
        candles = [
            candle(i, 10, 11, 9, 10 + i / 100.0)
            for i in range(8)
        ]
        weekly = pa._complete_weeks(candles)
        self.assertEqual(len(weekly), 1)
        self.assertEqual(pa._day(weekly[0]), date(2024, 1, 1))


class ActiveLevelsTest(unittest.TestCase):
    def test_optimized_clustering_matches_the_greedy_reference(self) -> None:
        rng = Random(7)
        candles = [candle(index, 100, 101, 99, 100) for index in range(90)]

        for _ in range(30):
            pivots = [
                pa.PivotEvent(
                    confirm_index=rng.randrange(1, 90),
                    pivot_date=date(2024, 1, 1),
                    price=rng.uniform(80.0, 120.0),
                    kind=rng.choice((pa.SUPPORT, pa.RESISTANCE)),
                    timeframe=rng.choice(("daily", "weekly")),
                )
                for _ in range(rng.randrange(8, 40))
            ]
            pivots.sort(key=lambda event: (event.confirm_index, event.price, event.kind))

            self.assertEqual(
                pa.active_levels(candles, 80, 2.0, pivots, pa.Params()),
                self._greedy_reference(candles, 80, 2.0, pivots, pa.Params()),
            )

    @staticmethod
    def _greedy_reference(
        daily: list[Candle],
        signal_index: int,
        atr: float,
        pivots: list[pa.PivotEvent],
        params: pa.Params,
    ) -> list[pa.Level]:
        current_day = pa._day(daily[signal_index])
        visible = [
            event
            for event in pivots
            if event.confirm_index <= signal_index
            and (
                (
                    event.timeframe == "daily"
                    and (current_day - event.pivot_date).days
                    <= params.daily_lookback_days
                )
                or (
                    event.timeframe == "weekly"
                    and (current_day - event.pivot_date).days
                    <= params.weekly_lookback_days
                )
            )
        ]
        remaining = list(visible)
        levels: list[pa.Level] = []
        while remaining:
            best_anchor = None
            best_group: list[pa.PivotEvent] = []
            for anchor in remaining:
                tolerance = pa._tol(anchor.price, atr, params)
                group = [
                    event
                    for event in remaining
                    if abs(event.price - anchor.price) <= tolerance
                ]
                if (
                    len(group) > len(best_group)
                    or (
                        len(group) == len(best_group)
                        and best_anchor is not None
                        and anchor.confirm_index > best_anchor.confirm_index
                    )
                ):
                    best_anchor = anchor
                    best_group = group
            if best_anchor is None:
                break
            if len(best_group) >= params.min_level_touches:
                levels.append(
                    pa.Level(
                        price=best_anchor.price,
                        touches=len(best_group),
                        support_touches=sum(
                            event.kind == pa.SUPPORT for event in best_group
                        ),
                        resistance_touches=sum(
                            event.kind == pa.RESISTANCE for event in best_group
                        ),
                        last_confirm_index=max(
                            event.confirm_index for event in best_group
                        ),
                        timeframes=tuple(
                            sorted({event.timeframe for event in best_group})
                        ),
                    )
                )
            group_ids = {id(event) for event in best_group}
            remaining = [
                event for event in remaining if id(event) not in group_ids
            ]
        levels.sort(
            key=lambda level: (
                level.touches,
                level.last_confirm_index,
                "weekly" in level.timeframes,
            ),
            reverse=True,
        )
        return levels[: params.max_levels]


class SetupTest(unittest.TestCase):
    def test_recovery_uses_close_confirmation_and_level_stop(self) -> None:
        candles = [
            candle(0, 99, 101, 98, 99),
            candle(1, 99, 102, 97, 98.5),
            candle(2, 98, 99, 96, 97),
            candle(3, 97, 101, 96, 100.5),
            candle(4, 101, 103, 100, 102),
        ]
        levels = [
            pa.Level(
                price=100.0,
                touches=4,
                support_touches=4,
                resistance_touches=0,
                last_confirm_index=2,
                timeframes=("daily",),
            ),
            pa.Level(
                price=110.0,
                touches=2,
                support_touches=0,
                resistance_touches=2,
                last_confirm_index=2,
                timeframes=("weekly",),
            ),
        ]
        setup = pa.detect_setup(
            "TESTUSDT",
            candles,
            3,
            levels,
            atr=1.0,
            risk_multiplier=1.0,
            market_state="test",
            params=pa.Params(),
        )
        self.assertIsNotNone(setup)
        assert setup is not None
        self.assertEqual(setup.kind, pa.SETUP_RECOVERY)
        self.assertEqual(setup.stop_price, 100.0)
        self.assertEqual(setup.target_price, 110.0)
        self.assertGreater(pa._nearest_target(levels, 100.5, 100.0, pa.Params())[1], 1.5)

    def test_rbs_requires_a_breakout_then_retest(self) -> None:
        candles = [
            candle(0, 98, 100.2, 97, 99),
            candle(1, 99, 100, 97, 98),
            candle(2, 98, 102, 98, 101.5),
            candle(3, 102, 104, 101, 103),
            candle(4, 103, 104, 100.2, 102),
        ]
        levels = [
            pa.Level(
                price=100.0,
                touches=3,
                support_touches=0,
                resistance_touches=3,
                last_confirm_index=1,
                timeframes=("daily",),
            ),
            pa.Level(
                price=108.0,
                touches=2,
                support_touches=0,
                resistance_touches=2,
                last_confirm_index=1,
                timeframes=("weekly",),
            ),
        ]
        setup = pa.detect_setup(
            "TESTUSDT",
            candles,
            4,
            levels,
            atr=1.0,
            risk_multiplier=1.0,
            market_state="test",
            params=pa.Params(),
        )
        self.assertIsNotNone(setup)
        assert setup is not None
        self.assertEqual(setup.kind, pa.SETUP_RESISTANCE_BREAKOUT)
        self.assertEqual(setup.target_price, 108.0)
        self.assertEqual(setup.position_pct, 10.0)
        self.assertAlmostEqual(setup.risk_pct, 10.0 * setup.stop_distance_pct / 100.0)

    def test_no_signal_when_stop_is_too_close(self) -> None:
        candles = [
            candle(0, 99, 100, 98, 99),
            candle(1, 99, 101, 98, 99.5),
            candle(2, 99.5, 101, 99, 100.05),
        ]
        levels = [
            pa.Level(100.0, 3, 3, 0, 1, ("daily",)),
            pa.Level(120.0, 2, 0, 2, 1, ("weekly",)),
        ]
        setup = pa.detect_setup(
            "TESTUSDT",
            candles,
            2,
            levels,
            atr=1.0,
            risk_multiplier=1.0,
            market_state="test",
            params=pa.Params(),
        )
        self.assertIsNone(setup)


class MarketFilterTest(unittest.TestCase):
    def test_btc_filter_is_joined_on_the_same_trading_day(self) -> None:
        btc = [
            candle(index, 100 + index, 101 + index, 99 + index, 100 + index)
            for index in range(260)
        ]
        symbol = [
            candle(index, 100, 101, 99, 100) for index in range(240, 251)
        ]
        btc_index = pa._btc_index_by_day(btc)[pa._day(symbol[5])]

        self.assertEqual(btc_index, 245)
        multiplier, state = pa.market_risk_multiplier(
            btc, btc_index, 1.0, symbol, 5, pa.Params()
        )
        self.assertEqual(multiplier, 1.0)
        self.assertEqual(state, "BTC趋势向上")

    def test_missing_btc_day_blocks_the_trade(self) -> None:
        multiplier, state = pa.market_risk_multiplier(
            [], None, 1.0, [candle(0, 100, 101, 99, 100)], 0, pa.Params()
        )
        self.assertEqual(multiplier, 0.0)
        self.assertEqual(state, "BTC同日数据缺失")


class SimulationTest(unittest.TestCase):
    def test_close_stop_exits_at_next_open_and_keeps_gap_loss(self) -> None:
        btc = [
            candle(index, 100 + index, 101 + index, 99 + index, 100 + index)
            for index in range(300)
        ]
        candles = [
            candle(240 + index, 100, 101, 99, 100) for index in range(30)
        ]
        candles[16] = candle(256, 100, 101, 99, 100)
        candles[17] = candle(257, 100, 101, 93, 94)
        candles[18] = candle(258, 90, 91, 89, 90)
        setup = pa.Setup(
            symbol="TESTUSDT",
            signal_index=15,
            signal_ms=candles[15].open_time_ms,
            kind=pa.SETUP_RESISTANCE_BREAKOUT,
            level_price=95.0,
            stop_price=95.0,
            stop_distance_pct=5.0,
            target_price=110.0,
            reward_risk=2.0,
            touches=3,
            risk_multiplier=1.0,
            risk_budget_pct=0.5,
            risk_pct=0.5,
            position_pct=10.0,
            market_state="test",
            notes=(),
        )

        def fake_detect(*args):
            signal_index = args[2]
            return setup if signal_index == 15 else None

        with mock.patch.object(pa, "detect_setup", side_effect=fake_detect):
            trades = pa.simulate_symbol("TESTUSDT", candles, btc)

        self.assertEqual(len(trades), 1)
        trade = trades[0]
        self.assertEqual(trade.entry_price, 100.0)
        self.assertEqual(trade.exit_price, 90.0)
        self.assertEqual(trade.exit_reason, pa.EXIT_STOP_CLOSE)
        self.assertLess(trade.r_multiple, -2.0)

    def test_portfolio_limits_concurrent_positions_and_ranks_visible_setups(
        self,
    ) -> None:
        panel = {
            symbol: [candle(0, 100, 101, 99, 100)]
            for symbol in ("AUSDT", "BUSDT", "CUSDT", "DUSDT")
        }

        def candidate(symbol: str, touches: int, entry_day: int) -> pa.TradeCandidate:
            setup = pa.Setup(
                symbol=symbol,
                signal_index=entry_day - 1,
                signal_ms=candle(entry_day - 1, 0, 0, 0, 0).open_time_ms,
                kind=pa.SETUP_RECOVERY,
                level_price=95.0,
                stop_price=95.0,
                stop_distance_pct=5.0,
                target_price=110.0,
                reward_risk=2.0,
                touches=touches,
                risk_multiplier=1.0,
                risk_budget_pct=0.5,
                risk_pct=0.5,
                position_pct=10.0,
                market_state="test",
                notes=(),
            )
            trade = pa.Trade(
                symbol=symbol,
                setup=setup.kind,
                signal_ms=setup.signal_ms,
                entry_ms=candle(entry_day, 0, 0, 0, 0).open_time_ms,
                entry_price=100.0,
                exit_ms=candle(entry_day + 5, 0, 0, 0, 0).open_time_ms,
                exit_price=100.0,
                stop_price=95.0,
                target_price=110.0,
                risk_pct=0.5,
                gross_return_pct=0.0,
                net_return_pct=-0.3,
                r_multiple=-0.06,
                equity_return_pct=-0.03,
                exit_reason=pa.EXIT_END,
                holding_days=6,
            )
            return pa.TradeCandidate(setup=setup, trade=trade)

        first = [
            candidate("AUSDT", 4, 1),
            candidate("BUSDT", 3, 1),
            candidate("CUSDT", 2, 1),
            candidate("DUSDT", 1, 1),
            candidate("AUSDT", 4, 2),
            candidate("AUSDT", 4, 8),
        ]
        with mock.patch.object(pa, "candidate_trades", side_effect=[first, [], [], []]):
            trades = pa.simulate_portfolio(panel, [])

        self.assertEqual(
            sorted(
                (trade.symbol, date_from_ms(trade.entry_ms))
                for trade in trades
            ),
            [
                ("AUSDT", date(2024, 1, 2)),
                ("AUSDT", date(2024, 1, 9)),
                ("BUSDT", date(2024, 1, 2)),
                ("CUSDT", date(2024, 1, 2)),
            ],
        )


class ValidationTest(unittest.TestCase):
    def test_placebo_shift_keeps_levels_around_entry_price(self) -> None:
        setup = pa.Setup(
            symbol="TESTUSDT",
            signal_index=3,
            signal_ms=1,
            kind=pa.SETUP_RECOVERY,
            level_price=95.0,
            stop_price=95.0,
            stop_distance_pct=5.0,
            target_price=110.0,
            reward_risk=2.0,
            touches=3,
            risk_multiplier=1.0,
            risk_budget_pct=0.5,
            risk_pct=0.5,
            position_pct=10.0,
            market_state="test",
            notes=(),
        )

        shifted = pav._shift_setup_levels(
            setup,
            entry_price=100.0,
            jitter=1.0,
            params=pa.Params(),
        )

        self.assertLess(shifted.stop_price, 100.0)
        self.assertGreater(shifted.target_price, 100.0)
        self.assertGreater(shifted.position_pct, 0.0)
        self.assertLessEqual(shifted.position_pct, pa.Params().max_position_pct)

    def test_placebo_control_keeps_the_rule_entry_count(self) -> None:
        candles = [candle(index, 100, 101, 99, 100) for index in range(6)]
        setup = pa.Setup(
            symbol="TESTUSDT",
            signal_index=3,
            signal_ms=candles[3].open_time_ms,
            kind=pa.SETUP_RECOVERY,
            level_price=95.0,
            stop_price=95.0,
            stop_distance_pct=5.0,
            target_price=110.0,
            reward_risk=2.0,
            touches=3,
            risk_multiplier=1.0,
            risk_budget_pct=0.5,
            risk_pct=0.5,
            position_pct=10.0,
            market_state="test",
            notes=(),
        )
        trade = pa.Trade(
            symbol="TESTUSDT",
            setup=setup.kind,
            signal_ms=setup.signal_ms,
            entry_ms=candles[4].open_time_ms,
            entry_price=100.0,
            exit_ms=candles[5].open_time_ms,
            exit_price=105.0,
            stop_price=95.0,
            target_price=110.0,
            risk_pct=0.5,
            gross_return_pct=5.0,
            net_return_pct=4.7,
            r_multiple=0.94,
            equity_return_pct=0.47,
            exit_reason=pa.EXIT_END,
            holding_days=2,
        )
        candidate = pa.TradeCandidate(setup=setup, trade=trade)

        with mock.patch.object(
            pa, "candidate_trades", return_value=[candidate]
        ), mock.patch.object(pa, "_trade_from_setup", return_value=trade):
            result = pav.placebo_control(
                {"TESTUSDT": candles},
                [],
                start_ms=candles[0].open_time_ms,
                end_ms=candles[-1].open_time_ms + DAY_MS,
                iterations=3,
                rule_trades=[trade],
                pivots_by_symbol={"TESTUSDT": []},
            )

        self.assertEqual(result.rule_trades, 1)
        self.assertEqual(result.mean_control_trades, 1.0)

    def test_profit_concentration_uses_gross_positive_r(self) -> None:
        def trade(symbol: str, r_multiple: float) -> pa.Trade:
            return pa.Trade(
                symbol=symbol,
                setup="x",
                signal_ms=1,
                entry_ms=2,
                entry_price=100,
                exit_ms=3,
                exit_price=100,
                stop_price=95,
                target_price=110,
                risk_pct=0.5,
                gross_return_pct=0,
                net_return_pct=0,
                r_multiple=r_multiple,
                equity_return_pct=0,
                exit_reason=pa.EXIT_END,
                holding_days=1,
            )

        trades = [
            trade("AUSDT", 3.0),
            trade("BUSDT", 1.0),
            trade("CUSDT", -2.0),
        ]
        self.assertAlmostEqual(pav._profit_share(trades), 0.75)


class CliDataTest(unittest.TestCase):
    def test_loader_drops_an_unfinished_daily_candle(self) -> None:
        class FakeClient:
            def load(self, symbol):
                return [candle(0, 100, 101, 99, 100), candle(1, 100, 101, 99, 100)]

            def candles(self, symbol, **kwargs):
                raise AssertionError("--no-refresh 不应调用会补下载的 candles")

        now_ms = candle(1, 0, 0, 0, 0).open_time_ms + 3_600_000
        with mock.patch.object(cli, "VisionKlineClient", return_value=FakeClient()):
            loaded = cli._load(["TESTUSDT"], refresh=False, now_ms=now_ms)

        self.assertEqual(len(loaded["TESTUSDT"]), 1)
        self.assertEqual(pa._day(loaded["TESTUSDT"][-1]), date(2024, 1, 1))


class ReportingTest(unittest.TestCase):
    def test_summary_tracks_drawdown_in_r(self) -> None:
        trades = [
            pa.Trade(
                symbol="A",
                setup="x",
                signal_ms=1,
                entry_ms=2,
                entry_price=100,
                exit_ms=3,
                exit_price=110,
                stop_price=95,
                target_price=110,
                risk_pct=0.5,
                gross_return_pct=10,
                net_return_pct=9.7,
                r_multiple=2.0,
                equity_return_pct=1.0,
                exit_reason=pa.EXIT_TARGET_CLOSE,
                holding_days=2,
            ),
            pa.Trade(
                symbol="A",
                setup="x",
                signal_ms=4,
                entry_ms=5,
                entry_price=100,
                exit_ms=6,
                exit_price=95,
                stop_price=95,
                target_price=110,
                risk_pct=0.5,
                gross_return_pct=-5,
                net_return_pct=-5.3,
                r_multiple=-1.0,
                equity_return_pct=-0.5,
                exit_reason=pa.EXIT_STOP_CLOSE,
                holding_days=2,
            ),
        ]
        summary = pa.summarize(trades)
        self.assertEqual(summary.trades, 2)
        self.assertAlmostEqual(summary.expectancy_r, 0.5)
        self.assertAlmostEqual(summary.profit_factor, 2.0)
        self.assertAlmostEqual(summary.max_drawdown_r, 1.0)


if __name__ == "__main__":
    unittest.main()

