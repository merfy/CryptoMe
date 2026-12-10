import unittest

from projects.momentum_scanner.clients.binance import Candle
from projects.momentum_scanner.config import settings
from projects.momentum_scanner.services import backtest_service as bt
from projects.momentum_scanner.services.veto_service import STATUS_TRIGGERED, VetoHit
from projects.momentum_scanner.tests.helpers import HOUR_MS, candle, make_candidate, make_result

ENTRY_MS = 1_700_000_000_000  # 对齐到整点即可，数值本身不重要
ENTRY_UTC = "2023-11-14T22:13:20+00:00"


def forward_candles(closes, entry_ms=ENTRY_MS):
    """entry_ms 开始的连续 1h K 线，收盘价按 closes 给。"""
    return [
        candle(entry_ms + i * HOUR_MS, c, c, c, c, 1_000_000.0)
        for i, c in enumerate(closes)
    ]


def fetcher_for(mapping):
    return lambda symbol, entry_ms: mapping.get(symbol, [])


class ParseUtcTest(unittest.TestCase):
    def test_accepts_z_suffix_and_offset(self):
        self.assertEqual(bt.parse_utc_ms("1970-01-01T00:00:10Z"), 10_000)
        self.assertEqual(bt.parse_utc_ms("1970-01-01T00:00:10+00:00"), 10_000)

    def test_naive_timestamp_is_treated_as_utc(self):
        self.assertEqual(bt.parse_utc_ms("1970-01-01T00:00:10"), 10_000)


class ReturnPctAtTest(unittest.TestCase):
    def test_picks_the_exact_candle(self):
        candles = forward_candles([0.9, 1.0, 1.1, 1.2])
        # 第 1 小时 = entry_ms 那根，第 4 小时 = 第 4 根
        self.assertAlmostEqual(bt.return_pct_at(1.0, candles, ENTRY_MS, 1), -10.0)
        self.assertAlmostEqual(bt.return_pct_at(1.0, candles, ENTRY_MS, 4), 20.0)

    def test_returns_none_when_candles_run_out(self):
        candles = forward_candles([1.1, 1.2])
        self.assertIsNone(bt.return_pct_at(1.0, candles, ENTRY_MS, 24))

    def test_returns_none_on_gap_instead_of_borrowing_a_neighbour(self):
        candles = forward_candles([1.1, 1.2, 1.3])[:1] + forward_candles([9.9, 9.9])[2:]
        self.assertIsNone(bt.return_pct_at(1.0, candles, ENTRY_MS, 2))

    def test_rejects_bad_input(self):
        candles = forward_candles([1.1])
        self.assertIsNone(bt.return_pct_at(None, candles, ENTRY_MS, 1))
        self.assertIsNone(bt.return_pct_at(0.0, candles, ENTRY_MS, 1))
        self.assertIsNone(bt.return_pct_at(1.0, candles, ENTRY_MS, 0))


class EvaluateTest(unittest.TestCase):
    def make_result(self, *, end_utc=ENTRY_UTC, candidates=None):
        return make_result(
            candidates or [make_candidate("AAAUSDT", price=1.0)], end_utc=end_utc
        )

    def test_computes_return_per_candidate(self):
        result = self.make_result(candidates=[
            make_candidate("AAAUSDT", price=1.0),
            make_candidate("BBBUSDT", price=2.0),
        ])
        fetch = fetcher_for({
            "AAAUSDT": forward_candles([1.1]),
            "BBBUSDT": forward_candles([1.8]),
        })
        outcomes = bt.evaluate(result, fetch, hours=1)

        self.assertEqual([o.symbol for o in outcomes], ["AAAUSDT", "BBBUSDT"])
        self.assertAlmostEqual(outcomes[0].return_pct, 10.0)
        self.assertAlmostEqual(outcomes[1].return_pct, -10.0)
        self.assertTrue(all(o.matured for o in outcomes))
        self.assertEqual(outcomes[0].hours, 1)

    def test_unfinished_horizon_is_pending_not_missing(self):
        result = self.make_result()
        fetch = fetcher_for({"AAAUSDT": forward_candles([1.1])})

        outcome = bt.evaluate(result, fetch, hours=72, now_ms=ENTRY_MS + HOUR_MS)[0]

        self.assertFalse(outcome.matured)
        self.assertIsNone(outcome.return_pct)

    def test_matured_but_missing_candles_counts_as_missing(self):
        result = self.make_result()
        outcome = bt.evaluate(
            result, fetcher_for({}), hours=1, now_ms=ENTRY_MS + 2 * HOUR_MS
        )[0]

        self.assertTrue(outcome.matured)
        self.assertIsNone(outcome.return_pct)

    def test_carries_tier_and_veto_codes(self):
        candidate = make_candidate(
            "AAAUSDT",
            veto=[VetoHit("VETO_DISTRIBUTION", STATUS_TRIGGERED, "上影")],
        )
        result = self.make_result(candidates=[candidate])
        outcome = bt.evaluate(result, fetcher_for({}), hours=1)[0]

        self.assertEqual(outcome.tier, "强势候选")
        self.assertEqual(outcome.veto_codes, ("VETO_DISTRIBUTION",))
        self.assertEqual(outcome.score_text, "5/5")

    def test_raises_without_end_utc(self):
        """老快照没记数据截止时刻，回测必须显式报错，不能猜时间。"""
        result = self.make_result(end_utc=None)
        with self.assertRaises(ValueError):
            bt.evaluate(result, fetcher_for({}), hours=1)


class BucketTest(unittest.TestCase):
    def outcome(self, symbol, return_pct, *, tier="强势候选", veto=(), matured=True,
                signals=()):
        return bt.ForwardOutcome(
            symbol=symbol,
            tier=tier,
            score_text="5/5",
            veto_codes=tuple(veto),
            entry_price=1.0,
            hours=24,
            matured=matured,
            return_pct=return_pct,
            distribution_signals=tuple(signals),
        )

    def test_average_median_win_rate(self):
        bucket = bt.bucket_of("x", [
            self.outcome("A", 10.0),
            self.outcome("B", 20.0),
            self.outcome("C", -30.0),
        ])
        self.assertEqual(bucket.count, 3)
        self.assertAlmostEqual(bucket.avg_return_pct, 0.0)
        self.assertAlmostEqual(bucket.median_return_pct, 10.0)
        self.assertAlmostEqual(bucket.win_rate, 2 / 3)
        self.assertAlmostEqual(bucket.best_pct, 20.0)
        self.assertAlmostEqual(bucket.worst_pct, -30.0)

    def test_pending_and_missing_are_counted_separately(self):
        bucket = bt.bucket_of("x", [
            self.outcome("A", 5.0),
            self.outcome("B", None, matured=False),
            self.outcome("C", None, matured=True),
        ])
        self.assertEqual((bucket.count, bucket.pending, bucket.missing), (1, 1, 1))

    def test_empty_bucket_has_no_statistics(self):
        bucket = bt.bucket_of("x", [])
        self.assertEqual(bucket.count, 0)
        self.assertIsNone(bucket.avg_return_pct)
        self.assertIsNone(bucket.win_rate)

    def test_by_tier_keeps_readable_order(self):
        outcomes = [
            self.outcome("A", 1.0, tier="观察候选"),
            self.outcome("B", 2.0, tier="强势候选"),
            self.outcome("C", 3.0, tier=None),
        ]
        buckets = bt.by_tier(outcomes)
        self.assertEqual([b.label for b in buckets], ["强势候选", "观察候选", "未入选"])

    def test_by_veto_splits_hit_and_clean(self):
        outcomes = [
            self.outcome("A", -5.0, veto=["VETO_DISTRIBUTION"]),
            self.outcome("B", 10.0),
            self.outcome("C", 20.0),
        ]
        breakdown = bt.by_veto(outcomes)

        self.assertEqual(len(breakdown), 1)
        code, hit, clean = breakdown[0]
        self.assertEqual(code, "VETO_DISTRIBUTION")
        self.assertEqual(hit.count, 1)
        self.assertAlmostEqual(hit.avg_return_pct, -5.0)
        self.assertEqual(clean.count, 2)
        self.assertAlmostEqual(clean.avg_return_pct, 15.0)
        self.assertAlmostEqual(clean.win_rate, 1.0)

    def test_by_veto_ignores_codes_nobody_hit(self):
        self.assertEqual(bt.by_veto([self.outcome("A", 1.0)]), [])


if __name__ == "__main__":
    unittest.main()


class DistributionSweepTest(unittest.TestCase):
    """M8 的阈值敏感性：`VETO_DISTRIBUTION` 该卡在几项信号上。"""

    def outcome(self, symbol, return_pct, signals=(), veto=()):
        return bt.ForwardOutcome(
            symbol=symbol,
            tier="强势候选",
            score_text="5/5",
            veto_codes=tuple(veto),
            entry_price=1.0,
            hours=24,
            matured=True,
            return_pct=return_pct,
            distribution_signals=tuple(signals),
        )

    def sample(self):
        return [
            self.outcome("A", -10.0, ["上影", "假突破"]),
            self.outcome("B", -20.0, ["上影", "假突破", "爆量滞涨"]),
            self.outcome("C", +5.0, ["上影"]),
            self.outcome("D", +8.0, []),
            self.outcome("E", +12.0, ["爆量滞涨"]),
        ]

    def test_histogram_counts_signals_per_candidate(self):
        self.assertEqual(bt.signal_histogram(self.sample()), {0: 1, 1: 2, 2: 1, 3: 1})

    def test_histogram_of_empty_input(self):
        self.assertEqual(bt.signal_histogram([]), {})

    def test_sweep_splits_hit_and_clean_at_every_threshold(self):
        sweep = bt.sweep_distribution_threshold(self.sample(), thresholds=(1, 2, 3))

        self.assertEqual([t for t, _, _ in sweep], [1, 2, 3])
        one, two, three = sweep
        self.assertEqual(one[1].count, 4)  # 至少 1 项：A B C E
        self.assertEqual(one[2].count, 1)  # 0 项：D
        self.assertEqual(two[1].count, 2)  # 至少 2 项：A B
        self.assertEqual(two[2].count, 3)
        self.assertEqual(three[1].count, 1)  # 至少 3 项：B
        self.assertAlmostEqual(three[1].avg_return_pct, -20.0)

    def test_sweep_average_is_taken_over_the_hit_group(self):
        _, two, _ = bt.sweep_distribution_threshold(self.sample(), thresholds=(2,))[0]
        self.assertAlmostEqual(two.avg_return_pct, -15.0)  # (-10 + -20) / 2

    def test_by_signal_isolates_one_signal_at_a_time(self):
        rows = dict((signal, (hit, clean)) for signal, hit, clean in bt.by_signal(self.sample()))

        hit, clean = rows["假突破"]
        self.assertEqual(hit.count, 2)
        self.assertEqual(clean.count, 3)
        self.assertAlmostEqual(hit.avg_return_pct, -15.0)

        hit, _ = rows["现货买盘背离"]
        self.assertEqual(hit.count, 0)
        self.assertEqual(hit.avg_return_pct, None)

    def test_by_signal_uses_the_four_known_signals(self):
        self.assertEqual(
            [signal for signal, _, _ in bt.by_signal(self.sample())],
            ["上影", "爆量滞涨", "假突破", "现货买盘背离"],
        )

    def test_pending_outcomes_do_not_pollute_the_hit_group(self):
        pending = bt.ForwardOutcome(
            symbol="Z", tier="强势候选", score_text="5/5", veto_codes=("VETO_DISTRIBUTION",),
            entry_price=1.0, hours=24, matured=False, return_pct=None,
            distribution_signals=("上影", "假突破"),
        )
        _, two, _ = bt.sweep_distribution_threshold(
            self.sample() + [pending], thresholds=(2,)
        )[0]
        self.assertEqual(two.count, 2)
        self.assertEqual(two.pending, 1)


class DropTokenizedTest(unittest.TestCase):
    """旧语料里混进来的代币化股票要剔掉，否则等于用已废弃的选币口径做验证。"""

    def test_matches_on_the_snapshot_name(self):
        tokens = [
            make_candidate(symbol="AAOIBUSDT", name="Applied Optoelectronics (bStocks Tokenized Stock)"),
            make_candidate(symbol="HOTUSDT", name="Hot Token"),
        ]
        kept, dropped = bt.drop_tokenized(tokens)

        self.assertEqual([c.symbol for c in kept], ["HOTUSDT"])
        self.assertEqual(dropped, ["AAOIBUSDT"])

    def test_matches_on_the_coingecko_id_even_if_the_name_is_clean(self):
        kept, dropped = bt.drop_tokenized(
            [make_candidate(symbol="XUSDT", name="Some Asset", coingecko_id="x-bstocks-tokenized-stock")]
        )

        self.assertEqual(kept, [])
        self.assertEqual(dropped, ["XUSDT"])

    def test_real_coins_survive(self):
        coins = [
            make_candidate(symbol="CFXUSDT", name="Conflux", coingecko_id="conflux-token"),
            make_candidate(symbol="ONDOUSDT", name="Ondo", coingecko_id="ondo-finance"),
            make_candidate(symbol="BTCUSDT", name="Bitcoin", coingecko_id="bitcoin"),
        ]
        kept, dropped = bt.drop_tokenized(coins)

        self.assertEqual([c.symbol for c in kept], ["CFXUSDT", "ONDOUSDT", "BTCUSDT"])
        self.assertEqual(dropped, [])

    def test_unmapped_candidate_is_kept(self):
        kept, dropped = bt.drop_tokenized(
            [make_candidate(symbol="NEWUSDT", name="Brand New", coingecko_id=None)]
        )

        self.assertEqual([c.symbol for c in kept], ["NEWUSDT"])
        self.assertEqual(dropped, [])


class LeverageSweepTest(unittest.TestCase):
    """VETO_LEVERAGE 是「OI 高 且 费率极端」的与条件，实测触发率 ~1%，
    等二元命中攒够样本不现实，所以拆成两个单变量扫描。"""

    def outcome(self, symbol, oi, funding, ret, *, matured=True):
        return bt.ForwardOutcome(
            symbol=symbol, tier="强势候选", score_text="5/5", veto_codes=(),
            entry_price=1.0, hours=24, matured=matured, return_pct=ret,
            oi_change_24h_pct=oi, funding_8h_pct=funding,
        )

    def test_oi_sweep_splits_at_the_threshold(self):
        _, hit, clean = bt.sweep_leverage_oi(
            [self.outcome("A", 30.0, 0.01, 10.0), self.outcome("B", 80.0, -0.01, -10.0)],
            thresholds=(50.0,),
        )[0]

        self.assertEqual(hit.count, 1)
        self.assertEqual(clean.count, 1)
        self.assertAlmostEqual(hit.avg_return_pct, -10.0)
        self.assertAlmostEqual(clean.avg_return_pct, 10.0)

    def test_funding_sweep_ignores_oi(self):
        # B 的 OI 是 0（完全没涨），但费率 0.30% 极端——费率这一半要单独看它。
        _, hit, clean = bt.sweep_leverage_funding(
            [self.outcome("A", 500.0, 0.02, 5.0), self.outcome("B", 0.0, 0.30, -5.0)],
            thresholds=(0.10,),
        )[0]

        self.assertEqual([hit.count, clean.count], [1, 1])
        self.assertAlmostEqual(hit.avg_return_pct, -5.0)

    def test_samples_missing_the_field_do_not_enter_either_group(self):
        _, hit, clean = bt.sweep_leverage_oi(
            [self.outcome("A", 80.0, None, 1.0), self.outcome("B", None, 0.05, 2.0)],
            thresholds=(50.0,),
        )[0]

        self.assertEqual(hit.count, 1)  # A
        self.assertEqual(clean.count, 0)  # B 没有 OI 数据，两边都不算

    def test_pending_samples_are_excluded(self):
        _, hit, clean = bt.sweep_leverage_oi(
            [self.outcome("P", 999.0, 0.9, None, matured=False)], thresholds=(50.0,)
        )[0]

        self.assertEqual([hit.count, clean.count], [0, 0])

    def test_evaluate_carries_the_leverage_inputs_through(self):
        candidate = make_candidate(symbol="HOTUSDT")
        candidate.oi_change_24h_pct = 85.3
        candidate.funding_8h_pct = -0.501

        outcomes = bt.evaluate(
            make_result([candidate]), fetcher_for({}), 1, now_ms=ENTRY_MS * 10
        )

        self.assertAlmostEqual(outcomes[0].oi_change_24h_pct, 85.3)
        self.assertAlmostEqual(outcomes[0].funding_8h_pct, -0.501)


def entry_path(closes, lows=None, highs=None, entry_ms=ENTRY_MS):
    """入场窗口的 1h K 线。默认低点 98（不触及 -3% 的 97 限价）。"""
    lows = list(lows) if lows is not None else [98.0] * len(closes)
    highs = list(highs) if highs is not None else [c * 1.01 for c in closes]
    return [
        candle(entry_ms + i * HOUR_MS, close, highs[i], lows[i], close, 1_000_000.0)
        for i, close in enumerate(closes)
    ]


class EntryProfileTest(unittest.TestCase):
    """入场时点画像：只换入场价，结算价固定；挂单没成交记 None（docs 23）。"""

    def test_flat_path_never_fills_pullbacks(self):
        candles = entry_path([100.0] * bt.ENTRY_WINDOW_HOURS)

        profile = bt.entry_profile("AAAAUSDT", "强势候选", 100.0, candles, ENTRY_MS)

        self.assertAlmostEqual(profile.market_pct, 0.0)
        self.assertEqual(set(profile.pullback_pct.values()), {None})
        self.assertAlmostEqual(profile.mfe_pct, 1.0)
        self.assertAlmostEqual(profile.mae_pct, -2.0)

    def test_pullback_fills_at_the_limit_price_not_the_close(self):
        closes = [100.0] * bt.ENTRY_WINDOW_HOURS
        closes[5] = 96.0  # 这一根的最低价才会去碰 97 / 95
        closes[-1] = 110.0
        lows = [98.0] * bt.ENTRY_WINDOW_HOURS
        lows[5] = 95.0

        profile = bt.entry_profile("AAAAUSDT", "强势候选", 100.0, entry_path(closes, lows), ENTRY_MS)

        self.assertAlmostEqual(profile.market_pct, 10.0)
        self.assertAlmostEqual(profile.pullback_pct[3.0], 110 / 97 * 100 - 100, places=6)
        self.assertAlmostEqual(profile.pullback_pct[5.0], 110 / 95 * 100 - 100, places=6)
        self.assertIsNone(profile.pullback_pct[8.0])  # 没跌到 -8%

    def test_ladder_treats_unfilled_tranche_as_cash(self):
        closes = [100.0] * bt.ENTRY_WINDOW_HOURS
        closes[-1] = 110.0

        profile = bt.entry_profile("AAAAUSDT", "强势候选", 100.0, entry_path(closes), ENTRY_MS)

        # 市价 +10%，两档回踩都没成交（记 0 收益）→ 平均 +3.33%
        self.assertAlmostEqual(profile.ladder_pct, 10.0 / 3, places=6)

    def test_delayed_entries_use_that_close_as_the_entry(self):
        closes = [100.0] * bt.ENTRY_WINDOW_HOURS
        closes[0] = 100.0
        closes[3] = 105.0
        closes[-1] = 110.0

        profile = bt.entry_profile("AAAAUSDT", "观察候选", 100.0, entry_path(closes), ENTRY_MS)

        self.assertAlmostEqual(profile.delay_pct[1], 10.0)
        self.assertAlmostEqual(profile.delay_pct[4], 110 / 105 * 100 - 100, places=6)

    def test_missing_candle_or_price_gives_none(self):
        candles = entry_path([100.0] * bt.ENTRY_WINDOW_HOURS)
        holed = [c for c in candles if c.open_time_ms != ENTRY_MS + 7 * HOUR_MS]

        self.assertIsNone(bt.entry_profile("A", "强势候选", 100.0, holed, ENTRY_MS))
        self.assertIsNone(bt.entry_profile("A", "强势候选", 0.0, candles, ENTRY_MS))
        self.assertIsNone(bt.entry_profile("A", "强势候选", None, candles, ENTRY_MS))

    def test_entry_values_and_unknown_key(self):
        candles = entry_path([100.0] * bt.ENTRY_WINDOW_HOURS)
        profile = bt.entry_profile("A", "强势候选", 100.0, candles, ENTRY_MS)

        self.assertEqual(bt.entry_values(profile, "market"), profile.market_pct)
        self.assertEqual(bt.entry_values(profile, "ladder"), profile.ladder_pct)
        self.assertIsNone(bt.entry_values(profile, "pb5"))
        with self.assertRaises(KeyError):
            bt.entry_values(profile, "pb5%")

    def test_summarise_counts_only_filled_samples(self):
        closes = [100.0] * bt.ENTRY_WINDOW_HOURS
        closes[-1] = 110.0
        filled = bt.entry_profile("A", "强势候选", 100.0, entry_path(closes, [94.0] * len(closes)), ENTRY_MS)
        unfilled = bt.entry_profile("B", "强势候选", 100.0, entry_path(closes), ENTRY_MS)

        row = bt.summarise_entry([filled, unfilled], "pb5", "挂 -5%")

        self.assertEqual((row.count, row.total), (1, 2))
        self.assertAlmostEqual(row.win_rate, 1.0)
        empty = bt.summarise_entry([unfilled], "pb5", "挂 -5%")
        self.assertEqual((empty.count, empty.avg_pct), (0, None))

    def test_group_by_tier_keeps_the_report_order(self):
        candles = entry_path([100.0] * bt.ENTRY_WINDOW_HOURS)
        profiles = [
            bt.entry_profile("W", "观察候选", 100.0, candles, ENTRY_MS),
            bt.entry_profile("S", "强势候选", 100.0, candles, ENTRY_MS),
            bt.entry_profile("M", None, 100.0, candles, ENTRY_MS),
        ]

        self.assertEqual(
            [tier for tier, _ in bt.group_by_tier(profiles)],
            ["强势候选", "观察候选", bt.MISSING_TIER],
        )

    def test_method_keys_match_the_constants(self):
        """report 里的 key 由 entry_values() 解析，写错一个就会整列报错。"""
        candles = entry_path([100.0] * bt.ENTRY_WINDOW_HOURS)
        profile = bt.entry_profile("A", "强势候选", 100.0, candles, ENTRY_MS)

        for _, key in bt.ENTRY_METHODS:
            self.assertIsNotNone(bt.summarise_entry([profile], key, ""))


class CostTest(unittest.TestCase):
    """2026-10-10：回测里的收益一直是毛的，扣掉手续费 + 滑点才是到手的钱。

    策略的边际只有 ±1% 量级，一个来回 0.30pp 足够把「平均 +0.2%」翻成负的，
    所以成本必须跟胜率一起报，不能只给毛收益。
    """

    def _outcomes(self, closes_by_symbol: dict, hours: int):
        result = make_result(
            candidates=[make_candidate(symbol, price=1.0) for symbol in closes_by_symbol],
            end_utc=ENTRY_UTC,
        )
        mapping = {s: forward_candles(c) for s, c in closes_by_symbol.items()}
        return bt.evaluate(result, fetcher_for(mapping), hours)

    def test_round_trip_cost_counts_both_sides(self):
        self.assertAlmostEqual(
            bt.ROUND_TRIP_COST_PCT,
            2 * (settings.TAKER_FEE_PCT + settings.SLIPPAGE_PCT),
        )

    def test_net_return_subtracts_percentage_points(self):
        self.assertAlmostEqual(bt.net_return_pct(1.0, 0.3), 0.7)

    def test_default_stays_gross(self):
        outcomes = self._outcomes({"AAAUSDT": [1.01]}, hours=1)

        self.assertAlmostEqual(bt.bucket_of("全部", outcomes).avg_return_pct, 1.0, places=6)

    def test_net_bucket_shifts_stats_and_can_flip_the_win_rate(self):
        # +0.2% 和 +1.0% 两个样本：毛收益胜率 100%，扣完成本只剩一半。
        outcomes = self._outcomes({"AAAUSDT": [1.002], "BBBUSDT": [1.01]}, hours=1)

        gross = bt.bucket_of("全部", outcomes)
        net = bt.bucket_of("全部", outcomes, bt.ROUND_TRIP_COST_PCT)

        self.assertAlmostEqual(gross.avg_return_pct, 0.6, places=6)
        self.assertAlmostEqual(net.avg_return_pct, 0.3, places=6)
        self.assertEqual(gross.win_rate, 1.0)
        self.assertEqual(net.win_rate, 0.5)

    def test_entry_summary_applies_cost_too(self):
        candles = entry_path([100.0] * bt.ENTRY_WINDOW_HOURS)
        profile = bt.entry_profile("A", "强势候选", 100.0, candles, ENTRY_MS)

        gross = bt.summarise_entry([profile], "market", "")
        net = bt.summarise_entry([profile], "market", "", bt.ROUND_TRIP_COST_PCT)

        self.assertAlmostEqual(
            gross.avg_pct - net.avg_pct, bt.ROUND_TRIP_COST_PCT, places=6
        )
