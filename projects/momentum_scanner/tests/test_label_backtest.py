"""标签分桶的统计测试：全是纯函数，样本也是自己造的。"""

from __future__ import annotations

import random
import unittest

from projects.momentum_scanner.services import label_backtest as lbl
from projects.momentum_scanner.services.backtest_service import ROUND_TRIP_COST_PCT, ForwardOutcome


def outcomes(rows: list[tuple[str, float | None, float | None]]) -> list[ForwardOutcome]:
    """(交易对, 毛收益, 24h涨幅) → 一组回测结果。"""
    return [
        ForwardOutcome(
            symbol=symbol,
            tier="强势候选",
            score_text="5/5",
            veto_codes=(),
            entry_price=1.0,
            hours=24,
            matured=True,
            return_pct=gross,
            change_24h_pct=change,
        )
        for symbol, gross, change in rows
    ]


def labeled(
    values: list[float], returns: list[float], *, snapshots: int = 1, field: str = "p"
) -> list[lbl.LabeledReturn]:
    """标签值 + 净收益 → 一批 LabeledReturn；快照名按 ``snapshots`` 轮着分。"""
    return [
        lbl.LabeledReturn(
            snapshot=f"snap{i % snapshots}",
            symbol=f"S{i}",
            tier=None,
            labels={field: value},
            net_return_pct=ret,
        )
        for i, (value, ret) in enumerate(zip(values, returns))
    ]


class BuildRowsTest(unittest.TestCase):
    def test_only_rows_with_labels_and_returns_count(self):
        rows = lbl.build_rows(
            outcomes([("AAAUSDT", 5.0, 20.0), ("BBBUSDT", None, 20.0), ("CCCUSDT", 5.0, 20.0)]),
            {"AAAUSDT": {"p_hype": 0.2}, "BBBUSDT": {"p_hype": 0.9}},
            "2026-10-08T041624Z",
            0.0,
        )

        self.assertEqual([row.symbol for row in rows], ["AAAUSDT"])

    def test_cost_is_deducted(self):
        rows = lbl.build_rows(
            outcomes([("AAAUSDT", 5.0, 20.0)]),
            {"AAAUSDT": {"p_hype": 0.2}},
            "snap",
            ROUND_TRIP_COST_PCT,
        )

        self.assertAlmostEqual(rows[0].net_return_pct, 5.0 - ROUND_TRIP_COST_PCT)

    def test_baseline_is_attached_for_comparison(self):
        """对照字段必须跟着标签一起进 rows：否则「Jev 有没有额外信息」无从回答。"""
        rows = lbl.build_rows(
            outcomes([("AAAUSDT", 5.0, 41.2)]), {"AAAUSDT": {"p_hype": 0.2}}, "snap", 0.0
        )

        self.assertEqual(rows[0].labels[lbl.BASELINE_FIELD], 41.2)
        self.assertEqual(rows[0].labels["p_hype"], 0.2)

    def test_missing_change_24h_leaves_no_baseline(self):
        rows = lbl.build_rows(
            outcomes([("AAAUSDT", 5.0, None)]), {"AAAUSDT": {"p_hype": 0.2}}, "snap", 0.0
        )

        self.assertNotIn(lbl.BASELINE_FIELD, rows[0].labels)


class SplitTest(unittest.TestCase):
    def test_threshold_is_the_median(self):
        # 样本量要过 MIN_SIDE_COUNT 那道门：两半各至少 8 个
        rows = labeled([0.1, 0.2, 0.3, 0.4] * 5, [0.0] * 20)

        self.assertAlmostEqual(lbl.median_threshold(rows, "p"), 0.25)

    def test_too_few_samples_gives_no_threshold(self):
        self.assertIsNone(lbl.median_threshold(labeled([0.1, 0.2], [0.0, 0.0]), "p"))

    def test_high_side_takes_the_ties(self):
        """切分用 ``>=``：否则中位数那一堆会被两边都漏掉。"""
        rows = labeled([0.1, 0.2, 0.2, 0.3], [0.0] * 4)

        low, high = lbl.split(rows, "p", 0.2)

        self.assertEqual(len(low), 1)
        self.assertEqual(len(high), 3)



class SpearmanTest(unittest.TestCase):
    def test_monotone_agreement_is_plus_one(self):
        rows = labeled(list(range(20)), [float(i) for i in range(20)])

        self.assertAlmostEqual(lbl.spearman(rows, "p"), 1.0, places=6)

    def test_monotone_disagreement_is_minus_one(self):
        rows = labeled(list(range(20)), [-float(i) for i in range(20)])

        self.assertAlmostEqual(lbl.spearman(rows, "p"), -1.0, places=6)

    def test_too_few_samples_is_none(self):
        self.assertIsNone(lbl.spearman(labeled([0.1, 0.2], [1.0, 2.0]), "p"))


class BootstrapTest(unittest.TestCase):
    def _clustered(self, snapshots: int, per_snapshot: int, label_of, return_of):
        rows = []
        for s in range(snapshots):
            for i in range(per_snapshot):
                rows.append(
                    lbl.LabeledReturn(
                        snapshot=f"snap{s}",
                        symbol=f"S{s}_{i}",
                        tier=None,
                        labels={"p": label_of(s, i)},
                        net_return_pct=return_of(s, i),
                    )
                )
        return rows

    def test_a_pure_noise_label_cannot_clear_zero(self):
        """标签和收益完全无关时，区间必须含 0——这是这套统计的下限要求。

        刻意不用「时点内效应恒定」那种构造：那种情况下块重抽确实会给出一个很窄的
        区间（每个时点看到的效应都一样），而那是**真的**一致，不是假阳性。
        这里让标签和收益各自独立随机，效应自然在每个时点都不一样。
        """
        rng = random.Random(7)
        rows = []
        for s in range(20):
            offset = rng.gauss(0.0, 4.0)  # 每个时点自己的大盘涨跌
            for i in range(8):
                rows.append(
                    lbl.LabeledReturn(
                        snapshot=f"snap{s}",
                        symbol=f"S{s}_{i}",
                        tier=None,
                        labels={"p": rng.random()},
                        net_return_pct=offset + rng.gauss(0.0, 3.0),
                    )
                )

        summary = lbl.summarise(rows, "p", "noul", iterations=600, seed=1)

        self.assertLessEqual(summary.ci_low, 0.0)
        self.assertGreaterEqual(summary.ci_high, 0.0)
        self.assertFalse(summary.decisive)

    def test_clustering_makes_the_interval_wide(self):
        """同一个时点里所有样本共享同一段行情，块重抽必须认这件事。

        构造：**每个时点自己的「标签效应」正负交替**——偶数时点高半多赚 5pp，
        奇数时点高半少赚 5pp。点估计因此回到 0，但那是「二十个时点互相抵消」的
        结果，不是「样本一致」的结果。区间必须把这个抵消过程如实反映出来（很宽），
        否则一个方向不明的标签会被读成显著：这正是几百个样本只来自几十个时点、
        还偏在两天时最容易犯的错。
        """
        rows = self._clustered(
            20, 10,
            lambda s, i: float(i),
            lambda s, i: (i - 5) * 1.0 * (1.0 if s % 2 == 0 else -1.0),
        )

        point, low, high = lbl.difference_ci(rows, "p", 5.0, iterations=600, seed=2)

        self.assertAlmostEqual(point, 0.0, places=6)
        # ±5pp 的效应在二十个时点里互相抵消，区间宽度落在 4pp 量级；
        # 把同快照的样本当独立信息会算出明显更窄的区间。
        self.assertGreater(high - low, 3.0)

    def test_a_real_signal_with_enough_snapshots_clears_zero(self):
        rows = self._clustered(
            20, 10, lambda s, i: float(i), lambda s, i: (i - 5) * 1.0 + (s % 3) * 0.05
        )

        point, low, high = lbl.difference_ci(rows, "p", 5.0, iterations=600, seed=3)

        self.assertGreater(point, 0.0)
        self.assertGreater(low, 0.0)

    def test_zero_iterations_falls_back_to_the_point_estimate(self):
        rows = labeled([0.0] * 10 + [1.0] * 10, [-1.0] * 10 + [1.0] * 10)

        point, low, high = lbl.difference_ci(rows, "p", 0.5, iterations=0)

        self.assertAlmostEqual(point, 2.0)
        self.assertEqual((low, high), (point, point))


class SummariseTest(unittest.TestCase):
    def _rows(self, count: int = 40) -> list[lbl.LabeledReturn]:
        return [
            lbl.LabeledReturn(
                snapshot=f"snap{i % 12}",
                symbol=f"S{i}",
                tier=None,
                labels={"p": float(i % 10)},
                net_return_pct=float(i % 10) - 5.0,
            )
            for i in range(count)
        ]

    def test_summary_reports_both_sides_and_the_verdict(self):
        summary = lbl.summarise(self._rows(), "p", "noul", iterations=200, seed=0)

        self.assertEqual(summary.low.count + summary.high.count, 40)
        self.assertGreater(summary.diff_pp, 0.0)
        self.assertGreater(summary.rho, 0.0)
        self.assertTrue(summary.decisive)

    def test_unknown_field_is_empty(self):
        summary = lbl.summarise(self._rows(), "nope", "noul", iterations=0)

        self.assertEqual(summary.low.count, 0)
        self.assertFalse(summary.decisive)

    def test_a_constant_label_is_unmeasurable_not_neutral(self):
        """整批语料里取值恒定（比如某个 shape 概率永远是 0）时，「差 = 0」要报成
        「测不了」，不能报成「没效果」——否则最像噪声的标签反而显得最无害。
        """
        rows = [
            lbl.LabeledReturn(snapshot=f"snap{i % 10}", symbol=f"S{i}", tier=None,
                              labels={"p": 0.0}, net_return_pct=float(i))
            for i in range(40)
        ]

        summary = lbl.summarise(rows, "p", "choice", iterations=100, seed=0)

        self.assertIn("切不出两半", summary.note)
        self.assertIsNone(summary.diff_pp)
        self.assertIsNone(summary.ci_low)
        self.assertFalse(summary.decisive)

    def test_thin_corpus_is_flagged(self):
        rows = [
            lbl.LabeledReturn(
                snapshot="only-one",
                symbol=f"S{i}",
                tier=None,
                labels={"p": float(i)},
                net_return_pct=float(i),
            )
            for i in range(40)
        ]

        summary = lbl.summarise(rows, "p", "noul", iterations=100, seed=0)

        self.assertEqual(summary.snapshots, 1)
        self.assertIn("时点", summary.note)


if __name__ == "__main__":
    unittest.main()


MICRO = 50_000_000.0
SMALL = 500_000_000.0
MID = 5_000_000_000.0


def with_caps(pairs: list[tuple[float, float, float]]) -> list[lbl.LabeledReturn]:
    """(市值, 标签, 净收益) → LabeledReturn；快照名轮着分，方便块重抽。"""
    return [
        lbl.LabeledReturn(
            snapshot=f"snap{i % 10}",
            symbol=f"S{i}",
            tier=None,
            labels={"p": value},
            net_return_pct=ret,
            market_cap_usd=cap,
        )
        for i, (cap, value, ret) in enumerate(pairs)
    ]


def block(cap: float, low_label: float, low_ret: float, high_label: float, high_ret: float, n: int):
    return [(cap, low_label, low_ret)] * n + [(cap, high_label, high_ret)] * n


class BandTest(unittest.TestCase):
    def test_band_comes_from_market_cap(self):
        self.assertEqual(lbl.band_of(with_caps([(MICRO, 0.5, 1.0)])[0]), "micro_cap")
        self.assertEqual(lbl.band_of(with_caps([(SMALL, 0.5, 1.0)])[0]), "small_cap")
        self.assertEqual(lbl.band_of(with_caps([(MID, 0.5, 1.0)])[0]), "mid_cap")

    def test_missing_market_cap_is_its_own_band(self):
        """没市值的样本既不能塞进任何一档，也不能悄悄丢掉。"""
        self.assertEqual(lbl.band_of(with_caps([(None, 0.5, 1.0)])[0]), lbl.UNKNOWN_BAND)

    def test_thresholds_are_per_band(self):
        rows = with_caps(block(MICRO, 0.2, 0.0, 0.8, 0.0, 8) + block(MID, 0.4, 0.0, 0.6, 0.0, 8))

        thresholds = lbl.band_thresholds(rows, "p")

        self.assertEqual(thresholds, {"micro_cap": 0.5, "mid_cap": 0.5})

    def test_thin_band_gets_no_threshold(self):
        """档内凑不出两半就不给阈值——不能拿 10 条样本硬切。"""
        rows = with_caps(block(MICRO, 0.2, 0.0, 0.8, 0.0, 5))

        self.assertEqual(lbl.band_thresholds(rows, "p"), {})


class StratifiedTest(unittest.TestCase):
    def test_a_pure_size_proxy_disappears_within_bands(self):
        """标签只是市值的代理时：不分层看着「极其显著」，分层之后是 0。

        micro 一律 -10%、mid 一律 +10%（档内没有差别），而标签在 micro 恒高、mid 恒低。
        全样本切两半等于把两个档次直接分开，差 −20pp；档内切两半两档都是 0。
        """
        rows = with_caps(block(MICRO, 0.85, -10.0, 0.95, -10.0, 16) + block(MID, 0.05, 10.0, 0.15, 10.0, 16))

        plain = lbl.summarise(rows, "p", "noul", iterations=0)
        stratified = lbl.stratified(rows, "p", iterations=0)

        self.assertAlmostEqual(plain.diff_pp, -20.0, places=6)
        self.assertAlmostEqual(stratified.pooled_diff_pp, 0.0, places=6)
        self.assertEqual(stratified.included, 64)
        # 市值那一列只有两个取值、并列很多，秩相关因此到不了 −1，但符号和量级对
        self.assertLess(stratified.cap_rho, -0.8)

    def test_a_within_band_effect_survives(self):
        """档内真的有差别时，分层之后还看得见（两档都是高标签 −10%、低标签 +5%）。"""
        rows = with_caps(
            block(MICRO, 0.2, 5.0, 0.8, -10.0, 20) + block(MID, 0.2, 5.0, 0.8, -10.0, 20)
        )

        summary = lbl.stratified(rows, "p", iterations=0)

        self.assertAlmostEqual(summary.pooled_diff_pp, -15.0, places=6)
        self.assertEqual(summary.included, 80)
        self.assertEqual([band.band for band in summary.bands], ["micro_cap", "mid_cap"])

    def test_pooled_difference_weights_bands_by_samples(self):
        """档内差按样本数加权，不是把大小档的话音算成一样大。

        micro 16 条差 +10pp，mid 64 条差 +2pp → (10×16 + 2×64) / 80 = 3.6，不是 6。
        """
        rows = with_caps(block(MICRO, 0.2, 0.0, 0.8, 10.0, 8) + block(MID, 0.2, 0.0, 0.8, 2.0, 32))

        summary = lbl.stratified(rows, "p", iterations=0)

        self.assertAlmostEqual(summary.pooled_diff_pp, 3.6, places=6)

    def test_unknown_band_is_compared_against_itself(self):
        rows = with_caps(block(None, 0.2, 5.0, 0.8, -5.0, 10) + block(MICRO, 0.2, 0.0, 0.8, 0.0, 10))

        summary = lbl.stratified(rows, "p", iterations=0)

        bands = {band.band: band.diff_pp for band in summary.bands}
        self.assertAlmostEqual(bands[lbl.UNKNOWN_BAND], -10.0, places=6)
        # 两档同等大：未知档 −10pp、micro 档 0 → 加权平均 −5pp
        self.assertAlmostEqual(summary.pooled_diff_pp, -5.0, places=6)

    def test_every_band_too_thin_is_unmeasurable(self):
        rows = with_caps(block(MICRO, 0.2, 0.0, 0.8, 0.0, 5))

        summary = lbl.stratified(rows, "p", iterations=0)

        self.assertIsNone(summary.pooled_diff_pp)
        self.assertIn("凑不出两半", summary.note)
        self.assertFalse(summary.decisive)

    def test_zero_iterations_falls_back_to_the_point_estimate(self):
        rows = with_caps(block(MICRO, 0.2, 0.0, 0.8, -5.0, 10))

        summary = lbl.stratified(rows, "p", iterations=0)

        self.assertEqual((summary.ci_low, summary.ci_high), (summary.pooled_diff_pp,) * 2)

    def test_bootstrap_keeps_a_within_band_signal_away_from_zero(self):
        """块重抽的区间：档内信号稳、时点够多时不该含 0。"""
        random.seed(1)
        rows = []
        for snapshot in range(12):
            base = random.uniform(-3.0, 3.0)
            rows.extend(
                with_caps(
                    block(MICRO, 0.2, base + 6.0, 0.8, base - 6.0, 10)
                    + block(MID, 0.2, base + 6.0, 0.8, base - 6.0, 10)
                )
            )
        rows = [
            lbl.LabeledReturn(
                snapshot=f"snap{i // 40}",
                symbol=row.symbol,
                tier=None,
                labels=row.labels,
                net_return_pct=row.net_return_pct,
                market_cap_usd=row.market_cap_usd,
            )
            for i, row in enumerate(rows)
        ]

        summary = lbl.stratified(rows, "p", iterations=400, seed=7)

        # 信号是负的（高标签更差），所以该看的是区间上界仍为负
        self.assertTrue(summary.decisive, summary)
        self.assertLess(summary.ci_high, 0.0)

    def test_cap_correlation_flags_a_positive_proxy(self):
        """标签跟着市值涨时，ρ(标签, ln 市值) 应该接近 +1。"""
        rows = with_caps(block(MICRO, 0.1, 0.0, 0.2, 0.0, 10) + block(MID, 0.8, 0.0, 0.9, 0.0, 10))

        summary = lbl.stratified(rows, "p", iterations=0)

        self.assertGreater(summary.cap_rho, 0.8)
